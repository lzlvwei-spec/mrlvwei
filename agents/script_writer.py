from __future__ import annotations

from agents.base import BaseAgent
from schemas.business_rules import ResolvedBusinessRules
from schemas.common import NodeName
from schemas.control import ChapterEvidenceItem, CharacterBibleEntry, PlotTimelineEntry, StoryMapBeat
from schemas.script import DialogueLine, EpisodeScript, SceneBlock, ScriptWriterInput, ScriptWriterOutput
from schemas.season import EpisodeCard


SHARP_LINE_BANK = [
    "做梦。",
    "排队。",
    "轮到你了。",
    "少装。",
    "这局不算你赢。",
    "你还不配。",
]

VISUAL_KEYWORDS = [
    "退婚",
    "闪婚",
    "续命",
    "婚书",
    "证据",
    "录音",
    "监控",
    "身份",
    "掉马",
    "真相",
    "护短",
    "站队",
    "翻盘",
    "反杀",
    "秘密",
]


class ScriptWriterAgent(BaseAgent):
    node_name = NodeName.script_writer
    prompt_filename = "script_writer.md"
    response_model = ScriptWriterOutput

    def run(self, payload: ScriptWriterInput) -> ScriptWriterOutput:
        heuristic_output = self._build_heuristic_output(payload)
        resolved_output, script_source = self._resolve_output(payload, heuristic_output)
        return ScriptWriterOutput(
            episode_scripts=resolved_output.episode_scripts,
            rule_trace=self._build_rule_trace(payload, script_source),
        )

    def _resolve_output(
        self,
        payload: ScriptWriterInput,
        heuristic_output: ScriptWriterOutput,
    ) -> tuple[ScriptWriterOutput, str]:
        mode = self.settings.script_writer_generation_mode
        if mode == "heuristic":
            return heuristic_output, "heuristic"

        last_error: Exception | None = None
        attempts = max(1, self.settings.script_writer_model_retries + 1)
        for _ in range(attempts):
            try:
                generated_output = self._generate_output_with_model(payload, heuristic_output)
                normalized = self._normalize_model_output(
                    generated_output=generated_output,
                    heuristic_output=heuristic_output,
                    payload=payload,
                )
                return normalized, "model"
            except Exception as exc:
                last_error = exc

        if self.settings.script_writer_model_fallback_to_heuristic:
            error_type = type(last_error).__name__ if last_error else "unknown"
            return heuristic_output, f"heuristic_fallback:{error_type}"
        if last_error is not None:
            raise last_error
        raise RuntimeError("Script writer model mode failed without an explicit error.")

    def _generate_output_with_model(
        self,
        payload: ScriptWriterInput,
        heuristic_output: ScriptWriterOutput,
    ) -> ScriptWriterOutput:
        return self.openai_client.structured_response(
            node_name=self.node_name,
            prompt=self.load_prompt(),
            input_payload=self._build_model_input_payload(payload, heuristic_output),
            response_model=ScriptWriterOutput,
        )

    def _build_model_input_payload(
        self,
        payload: ScriptWriterInput,
        heuristic_output: ScriptWriterOutput,
    ) -> dict:
        resolved = payload.resolved_rules
        tone_rule = resolved.style_guide.tone_by_subgenre.get(resolved.chosen_subgenre)
        return {
            "task": "只生成前十集结构化中文短剧剧本。",
            "selected_episode_cards": [card.model_dump(mode="json") for card in payload.episode_cards],
            "adaptation_summary": payload.adaptation_strategy.model_dump(mode="json"),
            "character_function_map": payload.character_function_map.model_dump(mode="json"),
            "style_guide": payload.style_guide.model_dump(mode="json"),
            "global_story_control": payload.global_story_control.model_dump(mode="json"),
            "character_bible": payload.character_bible.model_dump(mode="json") if payload.character_bible is not None else {},
            "plot_timeline": payload.plot_timeline.model_dump(mode="json") if payload.plot_timeline is not None else {},
            "full_text_readiness_report": (
                payload.full_text_readiness_report.model_dump(mode="json")
                if payload.full_text_readiness_report is not None
                else {}
            ),
            "script_batch_context": payload.script_batch_context.model_dump(mode="json"),
            "resolved_business_rules_summary": {
                "chosen_subgenre": resolved.chosen_subgenre,
                "style_guide": {
                    "dialogue_rules": resolved.style_guide.dialogue_rules.model_dump(mode="json"),
                    "scene_rules": resolved.style_guide.scene_rules.model_dump(mode="json"),
                    "tone": tone_rule.model_dump(mode="json") if tone_rule else {},
                },
                "character_functions": {
                    "roles": {
                        role_name: role_rule.model_dump(mode="json")
                        for role_name, role_rule in resolved.character_functions.roles.items()
                    },
                    "relationship_engines": [
                        item.model_dump(mode="json")
                        for item in resolved.character_functions.relationship_engines
                    ],
                },
                "subgenre_rule": resolved.subgenre_rule.model_dump(mode="json"),
            },
            "reference_heuristic_scripts": heuristic_output.model_dump(mode="json"),
            "output_contract": {
                "required_episode_count": len(payload.episode_cards),
                "required_episode_nos": [card.episode_no for card in payload.episode_cards],
                "required_scene_fields": [
                    "scene_no",
                    "location",
                    "time_of_day",
                    "weather",
                    "characters",
                    "dramatic_purpose",
                    "action",
                    "dialogue",
                    "exit_hook",
                ],
            },
        }

    def _normalize_model_output(
        self,
        *,
        generated_output: ScriptWriterOutput,
        heuristic_output: ScriptWriterOutput,
        payload: ScriptWriterInput,
    ) -> ScriptWriterOutput:
        requested_episode_nos = [card.episode_no for card in payload.episode_cards]
        generated_by_episode = {
            script.episode_no: script
            for script in generated_output.episode_scripts
            if script.episode_no in requested_episode_nos
        }
        heuristic_by_episode = {script.episode_no: script for script in heuristic_output.episode_scripts}

        normalized_scripts: list[EpisodeScript] = []
        for episode_no in requested_episode_nos:
            reference_script = heuristic_by_episode[episode_no]
            generated_script = generated_by_episode.get(episode_no)
            normalized_scripts.append(
                EpisodeScript(
                    episode_no=episode_no,
                    title=self._pick_value(generated_script, "title", reference_script.title),
                    opening_hook=self._pick_value(generated_script, "opening_hook", reference_script.opening_hook),
                    scenes=(
                        generated_script.scenes
                        if generated_script is not None and generated_script.scenes
                        else reference_script.scenes
                    ),
                    closing_hook=self._pick_value(generated_script, "closing_hook", reference_script.closing_hook),
                    writing_flags=self._merge_flags(
                        generated_script.writing_flags if generated_script is not None else [],
                        reference_script.writing_flags,
                    ),
                    source_refs=(
                        generated_script.source_refs
                        if generated_script is not None and generated_script.source_refs
                        else reference_script.source_refs
                    ),
                )
            )

        return ScriptWriterOutput(
            episode_scripts=normalized_scripts,
            rule_trace=[],
        )

    def _build_heuristic_output(self, payload: ScriptWriterInput) -> ScriptWriterOutput:
        resolved = payload.resolved_rules
        tone_words = self._resolve_tone_words(resolved)
        preferred_locations = resolved.style_guide.scene_rules.preferred_locations
        lead_a = payload.character_function_map.items[0].character_name
        lead_b = (
            payload.character_function_map.items[1].character_name
            if len(payload.character_function_map.items) > 1
            else "另一位主角"
        )
        antagonist = (
            payload.character_function_map.items[2].character_name
            if len(payload.character_function_map.items) > 2
            else "反派"
        )
        support_name = self._select_support_character(payload, {lead_a, lead_b, antagonist})
        relationship_hint = self._resolve_relationship_hint(payload, lead_a, lead_b)
        scripts: list[EpisodeScript] = []

        for card in payload.episode_cards:
            story_beat = self._select_story_beat(payload, card.episode_no)
            timeline_entry = self._select_timeline_entry(payload, card.episode_no)
            evidence = self._select_evidence(payload, card.episode_no)
            scenes = self._build_episode_scenes(
                card=card,
                lead_a=lead_a,
                lead_b=lead_b,
                antagonist=antagonist,
                support_name=support_name,
                preferred_locations=preferred_locations,
                tone_words=tone_words,
                relationship_engine=payload.adaptation_strategy.core_relationship_engine,
                relationship_hint=relationship_hint,
                story_beat=story_beat,
                timeline_entry=timeline_entry,
                evidence=evidence,
                previous_continuity=payload.script_batch_context.previous_batch_continuity.continuity_summary,
                style_hint=payload.style_guide,
                payload=payload,
            )
            scripts.append(
                EpisodeScript(
                    episode_no=card.episode_no,
                    title=f"第{card.episode_no}集：{card.objective[:12]}",
                    opening_hook=card.objective,
                    scenes=scenes,
                    closing_hook=card.cliffhanger,
                    writing_flags=self._build_writing_flags(card),
                    source_refs=card.source_refs,
                )
            )
        return ScriptWriterOutput(
            episode_scripts=scripts,
            rule_trace=[],
        )

    def _build_episode_scenes(
        self,
        *,
        card: EpisodeCard,
        lead_a: str,
        lead_b: str,
        antagonist: str,
        support_name: str | None,
        preferred_locations: list[str],
        tone_words: list[str],
        relationship_engine: str,
        relationship_hint: str,
        story_beat: StoryMapBeat | None,
        timeline_entry: PlotTimelineEntry | None,
        evidence: ChapterEvidenceItem | None,
        previous_continuity: str,
        style_hint: object,
        payload: ScriptWriterInput,
    ) -> list[SceneBlock]:
        scene_count = (
            3
            if "major_reversal" not in card.planning_flags and "strong_reveal" not in card.planning_flags
            else 4
        )
        scenes: list[SceneBlock] = []
        for scene_no in range(1, scene_count + 1):
            location = (
                preferred_locations[(card.episode_no + scene_no - 2) % len(preferred_locations)]
                if preferred_locations
                else "室内"
            )
            time_of_day = self._infer_time_of_day(
                card=card,
                scene_no=scene_no,
                story_beat=story_beat,
                timeline_entry=timeline_entry,
                evidence=evidence,
            )
            weather = self._infer_weather(
                card=card,
                scene_no=scene_no,
                location=location,
                tone_words=tone_words,
                story_beat=story_beat,
                timeline_entry=timeline_entry,
                evidence=evidence,
            )
            characters = self._select_characters(scene_no, lead_a, lead_b, antagonist, support_name)
            dramatic_purpose = self._build_dramatic_purpose(
                scene_no,
                card,
                relationship_engine,
                relationship_hint,
                tone_words,
                story_beat,
                timeline_entry,
            )
            action = self._build_action(
                scene_no,
                card,
                characters,
                tone_words,
                story_beat,
                timeline_entry,
                evidence,
                previous_continuity,
                payload,
            )
            dialogue = self._build_dialogue(
                scene_no,
                card,
                characters,
                tone_words,
                relationship_hint,
                story_beat,
                timeline_entry,
                evidence,
                payload,
            )
            exit_hook = self._build_exit_hook(scene_no, scene_count, card)
            scenes.append(
                SceneBlock(
                    scene_no=scene_no,
                    location=location,
                    time_of_day=time_of_day,
                    weather=weather,
                    characters=characters,
                    dramatic_purpose=dramatic_purpose,
                    action=action,
                    dialogue=dialogue,
                    exit_hook=exit_hook,
                )
            )
        return scenes

    def _select_characters(
        self,
        scene_no: int,
        lead_a: str,
        lead_b: str,
        antagonist: str,
        support_name: str | None,
    ) -> list[str]:
        if scene_no == 1:
            return [lead_a, lead_b]
        if scene_no == 2:
            return [lead_a, antagonist]
        if scene_no == 3 and support_name is not None:
            return [lead_a, lead_b, support_name]
        if scene_no == 3:
            return [lead_a, lead_b]
        return [lead_a, lead_b, antagonist]

    def _build_dramatic_purpose(
        self,
        scene_no: int,
        card: EpisodeCard,
        relationship_engine: str,
        relationship_hint: str,
        tone_words: list[str],
        story_beat: StoryMapBeat | None,
        timeline_entry: PlotTimelineEntry | None,
    ) -> str:
        tone = tone_words[(scene_no - 1) % len(tone_words)] if tone_words else "拉扯"
        beat_hint = story_beat.label if story_beat is not None else timeline_entry.title if timeline_entry is not None else relationship_engine
        if scene_no == 1:
            return f"先把“{beat_hint}”压到台前，同时把“{relationship_hint}”这条关系轴拧紧，情绪方向是“{tone}”。"
        if scene_no == 2:
            return f"把“{card.conflict}”变成正面对撞，并让本集回报开始落地，情绪方向是“{tone}”。"
        if scene_no == 3:
            return f"把“{card.new_information}”变成下一步动作，同时把本场悬念压向场尾。"
        return f"用更强的揭露或翻盘，让“{card.payoff}”真正兑现。"

    def _build_action(
        self,
        scene_no: int,
        card: EpisodeCard,
        characters: list[str],
        tone_words: list[str],
        story_beat: StoryMapBeat | None,
        timeline_entry: PlotTimelineEntry | None,
        evidence: ChapterEvidenceItem | None,
        previous_continuity: str,
        payload: ScriptWriterInput,
    ) -> str:
        tone = tone_words[(scene_no - 1) % len(tone_words)] if tone_words else "正面碰撞"
        subject = self._display_character_name(payload, characters[0], fallback="主角")
        target = self._display_character_name(
            payload,
            characters[1] if len(characters) > 1 else characters[0],
            fallback="对面的人",
        )
        third_party = (
            self._display_character_name(payload, characters[2], fallback="旁观的人")
            if len(characters) > 2
            else None
        )
        focus_hint = self._visual_phrase(
            story_beat.label if story_beat is not None else "",
            story_beat.summary if story_beat is not None else "",
            timeline_entry.title if timeline_entry is not None else "",
            timeline_entry.summary if timeline_entry is not None else "",
            card.objective,
            fallback="当前主冲突",
        )
        evidence_hint = self._visual_phrase(
            evidence.summary if evidence is not None else "",
            card.new_information,
            card.payoff,
            fallback="关键底牌",
        )
        if focus_hint in {subject, target, third_party}:
            focus_hint = "当前主冲突"
        if evidence_hint in {subject, target, third_party}:
            evidence_hint = "关键底牌"
        opening_action, response_action = self._scene_action_pair(scene_no)
        result_hint = self._scene_result_phrase(card, scene_no, payload)
        continuity_hint = self._continuity_phrase(previous_continuity)

        action_lines = [
            f"{subject}{opening_action}{target}，先把{focus_hint}逼到台面。",
            f"{target}{response_action}，现场气氛一下转成{tone}，{result_hint}。",
        ]
        if third_party is not None:
            action_lines.append(f"{third_party}在旁边看清局势，当场把{evidence_hint}坐实。")
        else:
            action_lines.append(f"{evidence_hint}被顺手挑明，下一步动作立刻接上。")
        if continuity_hint:
            action_lines.append(continuity_hint)
        return "".join(action_lines)

    def _build_dialogue(
        self,
        scene_no: int,
        card: EpisodeCard,
        characters: list[str],
        tone_words: list[str],
        relationship_hint: str,
        story_beat: StoryMapBeat | None,
        timeline_entry: PlotTimelineEntry | None,
        evidence: ChapterEvidenceItem | None,
        payload: ScriptWriterInput,
    ) -> list[DialogueLine]:
        a = characters[0]
        b = characters[1] if len(characters) > 1 else characters[0]
        sharp = SHARP_LINE_BANK[(card.episode_no + scene_no - 2) % len(SHARP_LINE_BANK)]
        tone = tone_words[(scene_no - 1) % len(tone_words)] if tone_words else "拉扯"
        evidence_text = evidence.summary if evidence is not None else card.new_information
        beat_text = (
            story_beat.label
            if story_beat is not None
            else timeline_entry.title
            if timeline_entry is not None
            else card.objective
        )
        guard_a = self._character_voice_hint(payload, a)
        guard_b = self._character_voice_hint(payload, b)

        if scene_no == 1:
            return [
                DialogueLine(speaker=a, text="这局我不退。", subtext=f"{guard_a}；先把“{beat_text}”压上来。"),
                DialogueLine(speaker=b, text="那你就别躲。", subtext=f"{guard_b}；逼出正面回应。"),
                DialogueLine(speaker=a, text=sharp, subtext="给本集一根能切片的短句。"),
                DialogueLine(speaker=b, text="先顶住，再翻盘。", subtext=f"关系轴：{relationship_hint}；情绪词：{tone}。"),
            ]
        if scene_no == 2:
            return [
                DialogueLine(speaker=b, text="你真以为你赢了？", subtext=f"{guard_b}；继续加压。"),
                DialogueLine(speaker=a, text="轮到我翻你了。", subtext=f"{guard_a}；反击开始。"),
                DialogueLine(speaker=b, text="你拿什么翻？", subtext="逼出底牌。"),
                DialogueLine(speaker=a, text="拿你最怕的那一条。", subtext=f"把“{evidence_text}”打实。"),
            ]
        if scene_no == 3:
            return [
                DialogueLine(speaker=a, text="证据在我手里。", subtext=f"新增信息落地：{evidence_text}"),
                DialogueLine(speaker=b, text="那就动手。", subtext="推进下一步。"),
                DialogueLine(speaker=a, text="这次不让。", subtext="关系张力继续拉高。"),
                DialogueLine(speaker=b, text="你赢，我站你。", subtext="护短和站队兑现。"),
            ]
        return [
            DialogueLine(speaker=a, text="你找错人了。", subtext=f"{guard_a}；揭露开始。"),
            DialogueLine(speaker=b, text="原来是你。", subtext="关系升级。"),
            DialogueLine(speaker=characters[-1], text="不可能。", subtext="反派失控。"),
            DialogueLine(speaker=a, text="晚了。", subtext="翻盘落地。"),
        ]

    def _build_exit_hook(self, scene_no: int, scene_count: int, card: EpisodeCard) -> str | None:
        if scene_no == scene_count:
            return card.cliffhanger
        if scene_no == scene_count - 1:
            return "下一秒，最关键的人到了。"
        return "这口气还没落下，下一步已经逼到眼前。"

    def _scene_action_pair(self, scene_no: int) -> tuple[str, str]:
        action_pairs = [
            ("先一步拦住", "抬眼顶回去，半步不退"),
            ("把人当众逼到台面，伸手压住", "反手拍开，顺势亮底牌"),
            ("顺着线索追过去，直接逼问", "当场改口站队，把局面往前推"),
            ("抬手叫停全场，当众点破", "失手露怯，场面当场翻面"),
        ]
        return action_pairs[min(scene_no - 1, len(action_pairs) - 1)]

    def _scene_result_phrase(
        self,
        card: EpisodeCard,
        scene_no: int,
        payload: ScriptWriterInput,
    ) -> str:
        if scene_no == 1:
            return f"先把{self._visual_phrase(card.conflict, fallback='主冲突')}压实"
        if scene_no == 2:
            return f"把{self._visual_phrase(card.payoff, fallback='本集回报')}往前送了一步"
        if scene_no == 3:
            return f"连着带出{self._visual_phrase(card.new_information, fallback='新增信息')}"
        reveal_hint = self._visual_phrase(card.cliffhanger, fallback="更大的悬念")
        return f"顺手把{reveal_hint}压向场尾"

    def _continuity_phrase(self, previous_continuity: str) -> str:
        normalized = self._normalize_text(previous_continuity)
        if not normalized or any(
            phrase in normalized for phrase in ["首批剧本写作", "无上一批", "开篇控制", "直接承接全局"]
        ):
            return ""
        if "未回收" in normalized or "没回收" in normalized:
            return "上一场埋下的问题还没落地，这场直接接着算。"
        if "关系" in normalized:
            return "上一轮留下的关系账还没清，这场继续往前逼。"
        if "秘密" in normalized or "真相" in normalized:
            return "上一轮压住的秘密没有散，这场顺手把疑点再顶高一格。"
        return "上一轮悬着的事还没完，这场顺势把火继续烧下去。"

    def _visual_phrase(self, *texts: str, fallback: str) -> str:
        normalized_parts = [self._normalize_text(text) for text in texts if text]
        for text in normalized_parts:
            for keyword in VISUAL_KEYWORDS:
                if keyword in text:
                    return keyword
        for text in normalized_parts:
            cleaned = self._short_text(text, max_chars=12)
            if cleaned and not self._looks_like_raw_excerpt(cleaned):
                return cleaned
        return fallback

    def _display_character_name(self, payload: ScriptWriterInput, raw_name: str, *, fallback: str) -> str:
        normalized = self._normalize_text(raw_name)
        if not normalized:
            return fallback
        search_pool = payload.character_bible.characters if payload.character_bible is not None else payload.global_story_control.character_bible
        for entry in search_pool:
            if entry.character_name and entry.character_name in normalized:
                return self._sanitize_name_fragment(entry.character_name, fallback=fallback)
        return self._sanitize_name_fragment(normalized, fallback=fallback)

    @staticmethod
    def _sanitize_name_fragment(name: str, *, fallback: str) -> str:
        normalized = ScriptWriterAgent._normalize_text(name)
        for suffix in ["站在", "出现在", "的人", "忽然", "突然", "此时", "已经"]:
            if suffix in normalized:
                normalized = normalized.split(suffix, 1)[0].strip(" ，。；、")
        if any(item in normalized for item in ["门口", "走廊", "公司", "医院", "酒店", "停车场", "病房", "家里", "客厅"]):
            return fallback
        return normalized[:6] if normalized else fallback

    @staticmethod
    def _normalize_text(text: str) -> str:
        return (
            text.replace("\n", "")
            .replace("“", "")
            .replace("”", "")
            .replace('"', "")
            .replace("：", "，")
            .replace(":", "，")
            .strip(" ，。；、")
        )

    @staticmethod
    def _short_text(text: str, *, max_chars: int) -> str:
        normalized = ScriptWriterAgent._normalize_text(text)
        if not normalized:
            return ""
        for splitter in ["，", "。", "；", "、", " "]:
            if splitter in normalized:
                normalized = normalized.split(splitter, 1)[0].strip()
                break
        return normalized[:max_chars].strip(" ，。；、")

    @staticmethod
    def _looks_like_raw_excerpt(text: str) -> bool:
        if len(text) >= 11:
            return True
        banned = ["忽然", "仿佛", "只见", "原来", "此时", "然后", "已经"]
        motion_fillers = ["站在", "走到", "来到", "看着", "望着"]
        return any(item in text for item in [*banned, *motion_fillers])

    def _infer_time_of_day(
        self,
        *,
        card: EpisodeCard,
        scene_no: int,
        story_beat: StoryMapBeat | None,
        timeline_entry: PlotTimelineEntry | None,
        evidence: ChapterEvidenceItem | None,
    ) -> str:
        context = " ".join(
            filter(
                None,
                [
                    story_beat.label if story_beat is not None else "",
                    story_beat.summary if story_beat is not None else "",
                    timeline_entry.title if timeline_entry is not None else "",
                    timeline_entry.summary if timeline_entry is not None else "",
                    evidence.summary if evidence is not None else "",
                    card.objective,
                    card.new_information,
                    card.cliffhanger,
                ],
            )
        )
        keyword_map = [
            ("凌晨", "凌晨"),
            ("深夜", "深夜"),
            ("夜里", "深夜"),
            ("夜色", "夜晚"),
            ("夜晚", "夜晚"),
            ("晚上", "夜晚"),
            ("傍晚", "傍晚"),
            ("黄昏", "傍晚"),
            ("午后", "下午"),
            ("下午", "下午"),
            ("中午", "中午"),
            ("上午", "上午"),
            ("清晨", "清晨"),
            ("早晨", "清晨"),
            ("晨雾", "清晨"),
            ("天亮", "清晨"),
        ]
        for keyword, label in keyword_map:
            if keyword in context:
                return label
        if card.episode_no == 1 and scene_no == 1:
            return "清晨"
        if scene_no == 1:
            return "白天"
        if scene_no == 2:
            return "下午"
        if scene_no == 3:
            return "傍晚"
        return "夜晚"

    def _infer_weather(
        self,
        *,
        card: EpisodeCard,
        scene_no: int,
        location: str,
        tone_words: list[str],
        story_beat: StoryMapBeat | None,
        timeline_entry: PlotTimelineEntry | None,
        evidence: ChapterEvidenceItem | None,
    ) -> str:
        context = " ".join(
            filter(
                None,
                [
                    location,
                    story_beat.label if story_beat is not None else "",
                    story_beat.summary if story_beat is not None else "",
                    timeline_entry.title if timeline_entry is not None else "",
                    timeline_entry.summary if timeline_entry is not None else "",
                    evidence.summary if evidence is not None else "",
                    card.conflict,
                    card.new_information,
                    *tone_words[:2],
                ],
            )
        )
        keyword_map = [
            ("暴雨", "暴雨"),
            ("大雨", "大雨"),
            ("雨", "雨天"),
            ("雪", "雪天"),
            ("雾", "多雾"),
            ("阴", "阴天"),
            ("晴", "晴天"),
            ("阳光", "晴天"),
            ("雷", "闷雷天"),
        ]
        for keyword, label in keyword_map:
            if keyword in context:
                return label
        if any(item in location for item in ["门口", "停车场", "走廊"]):
            return "阴天"
        if any(item in location for item in ["医院", "公司", "餐厅", "酒店", "家"]):
            return "室内，窗外阴天"
        if "拉扯" in context or "压抑" in context:
            return "阴天"
        if "反击" in context or "翻盘" in context:
            return "晴天"
        return "晴天"

    def _build_writing_flags(self, card: EpisodeCard) -> list[str]:
        flags = list(card.planning_flags)
        if card.episode_no <= 3:
            flags.append("relationship_or_conflict_established")
        if "early_payoff" in card.planning_flags:
            flags.append("payoff_landed")
        if "major_reversal" in card.planning_flags:
            flags.append("major_reversal_written")
        if "strong_reveal" in card.planning_flags:
            flags.append("strong_reveal_written")
        if "paywall_candidate" in card.planning_flags:
            flags.append("hook_strengthened_for_paywall")
        return flags

    def _resolve_tone_words(self, resolved: ResolvedBusinessRules) -> list[str]:
        tone_rule = resolved.style_guide.tone_by_subgenre.get(resolved.chosen_subgenre)
        return tone_rule.tone if tone_rule else ["拉扯", "反击", "推进"]

    def _select_story_beat(self, payload: ScriptWriterInput, episode_no: int) -> StoryMapBeat | None:
        story_map = payload.script_batch_context.global_story_map or payload.global_story_control.global_story_map
        if not story_map:
            return None
        local_index = min(
            len(story_map) - 1,
            max(0, episode_no - payload.script_batch_context.episode_start),
        )
        return story_map[local_index]

    def _select_timeline_entry(self, payload: ScriptWriterInput, episode_no: int) -> PlotTimelineEntry | None:
        timeline = payload.plot_timeline.timeline if payload.plot_timeline is not None else []
        if not timeline:
            return None
        if len(payload.episode_cards) <= 1:
            return timeline[0]
        local_offset = episode_no - payload.episode_cards[0].episode_no
        ratio = local_offset / max(1, len(payload.episode_cards) - 1)
        index = round(ratio * max(0, len(timeline) - 1))
        return timeline[min(len(timeline) - 1, max(0, index))]

    def _select_evidence(self, payload: ScriptWriterInput, episode_no: int) -> ChapterEvidenceItem | None:
        evidence_items = payload.script_batch_context.current_batch_chapter_evidence
        if not evidence_items:
            return None
        local_index = min(
            len(evidence_items) - 1,
            max(0, episode_no - payload.script_batch_context.episode_start),
        )
        return evidence_items[local_index]

    def _select_support_character(self, payload: ScriptWriterInput, exclude: set[str]) -> str | None:
        search_pool = payload.character_bible.characters if payload.character_bible is not None else payload.global_story_control.character_bible
        for entry in search_pool:
            if entry.character_name not in exclude and entry.role_type in {"support", "utility"}:
                return entry.character_name
        return None

    def _resolve_relationship_hint(self, payload: ScriptWriterInput, lead_a: str, lead_b: str) -> str:
        search_pool = payload.character_bible.characters if payload.character_bible is not None else payload.global_story_control.character_bible
        for entry in search_pool:
            if entry.character_name in {lead_a, lead_b} and entry.relationship_axes:
                return entry.relationship_axes[0]
        return payload.adaptation_strategy.core_relationship_engine

    def _resolve_guardrail_hint(self, payload: ScriptWriterInput, characters: list[str]) -> str:
        search_pool = payload.character_bible.characters if payload.character_bible is not None else payload.global_story_control.character_bible
        hints: list[str] = []
        for name in characters[:2]:
            entry = next((item for item in search_pool if item.character_name == name), None)
            if entry is not None and entry.do_not_break_rules:
                hints.append(f"{name}不能偏离“{entry.do_not_break_rules[0]}”")
        return "；".join(hints[:2])

    def _character_voice_hint(self, payload: ScriptWriterInput, character_name: str) -> str:
        search_pool = payload.character_bible.characters if payload.character_bible is not None else payload.global_story_control.character_bible
        entry = next((item for item in search_pool if item.character_name == character_name), None)
        if entry is None:
            return "保持当前场面立场"
        if entry.stable_traits:
            return f"保持{entry.stable_traits[0]}"
        if entry.core_desire:
            return f"围绕“{entry.core_desire}”说话"
        return "保持当前场面立场"

    def _build_rule_trace(self, payload: ScriptWriterInput, script_source: str) -> list[str]:
        character_bible_count = (
            payload.character_bible.total_characters
            if payload.character_bible is not None
            else len(payload.global_story_control.character_bible)
        )
        timeline_event_count = payload.plot_timeline.total_events if payload.plot_timeline is not None else 0
        readiness_status = (
            payload.full_text_readiness_report.gate_passed
            if payload.full_text_readiness_report is not None
            else False
        )
        return [
            f"generation_mode={self.settings.script_writer_generation_mode}",
            f"script_source={script_source}",
            f"subgenre={payload.resolved_rules.chosen_subgenre}",
            f"relationship_engine={payload.adaptation_strategy.core_relationship_engine}",
            f"tone={payload.style_guide.tone}",
            f"dialogue_rules={', '.join(payload.style_guide.dialogue_rules[:3])}",
            f"pacing_rules={', '.join(payload.style_guide.pacing_rules[:3])}",
            f"frontloaded_payoffs={', '.join(payload.adaptation_strategy.frontloaded_payoffs[:3])}",
            f"batch_id={payload.script_batch_context.batch_id}",
            f"global_story_map_beats={len(payload.script_batch_context.global_story_map)}",
            f"character_bible_entries={character_bible_count}",
            f"timeline_event_count={timeline_event_count}",
            f"secret_reveal_entries={len(payload.script_batch_context.secret_reveal_table)}",
            f"current_batch_evidence={len(payload.script_batch_context.current_batch_chapter_evidence)}",
            f"readiness_gate_passed={readiness_status}",
        ]

    @staticmethod
    def _pick_value(script: EpisodeScript | None, field_name: str, fallback: str) -> str:
        if script is None:
            return fallback
        value = getattr(script, field_name)
        return value or fallback

    @staticmethod
    def _merge_flags(primary: list[str], fallback: list[str]) -> list[str]:
        merged: list[str] = []
        for flag in [*primary, *fallback]:
            if flag and flag not in merged:
                merged.append(flag)
        return merged
