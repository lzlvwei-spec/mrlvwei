from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Any

from config import Settings, get_settings
from schemas.presentation import DownloadOption, ReadableArtifactEnvelope, ReadableField
from services.persistence import PersistenceService


ARTIFACT_TITLES = {
    "resolved_business_rules.json": "规则快照",
    "project_evaluator.json": "立项评估结果",
    "initial_global_story_control.json": "初始全局控制文件",
    "chapter_chunk_index.json": "章节块索引",
    "chunk_extractions.json": "章节块抽取结果",
    "global_story_control.json": "全局故事控制文件",
    "sanitized_story_control.json": "策划清洗后的全局控制文件",
    "character_bible.json": "人物圣经",
    "sanitized_character_bible.json": "策划清洗后的人物圣经",
    "plot_timeline.json": "剧情时间线",
    "sanitized_plot_timeline.json": "策划清洗后的剧情时间线",
    "reveal_plan.json": "秘密揭露计划",
    "full_text_readiness_report.json": "全文理解合格报告",
    "commercial_adapter.json": "改编策划结果",
    "episode_planner.json": "分集规划结果",
    "script_writer.json": "前 10 集剧本",
    "qa_growth.json": "质检增长结果",
    "run_summary.md": "运行摘要",
    "novel_ingest.json": "小说导入结果",
    "ip_decomposer.json": "原著拆解结果",
    "story_sanitizer.json": "策划清洗结果",
}

SUBGENRE_LABELS = {
    "urban_reverse": "现言逆袭",
    "urban_sweet": "现言甜宠",
    "family_ethics": "家庭伦理",
    "female_awakening": "女性觉醒",
    "high_concept_romance": "高概念爱情",
    "rural_local_life": "乡土生活",
    "quality_male_intrigue": "精品男频",
}

AUDIENCE_LABELS = {
    "female_18_34": "女性 18-34 核心受众",
    "urban_young_mixed": "年轻都市混合受众",
    "family_midlife_40_59": "家庭中年受众",
    "silver_60_plus": "银发受众",
    "male_quality_segment": "男频品质受众",
}

GO_NO_GO_LABELS = {
    "go": "建议立项",
    "conditional_go": "谨慎立项",
    "no_go": "暂不建议立项",
}

SEASON_TEMPLATE_LABELS = {
    "season_40_ep": "40 集模板",
    "season_60_ep": "60 集模板",
    "season_80_ep": "80 集模板",
    "season_100_ep": "100 集模板",
}


@dataclass
class FormattedArtifact:
    display_title: str
    summary_fields: list[ReadableField]
    readable_html: str
    readable_markdown: str
    filename_stem: str
    available_formats: list[str]


class ArtifactPresenter:
    def __init__(
        self,
        persistence: PersistenceService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.persistence = persistence or PersistenceService(self.settings)
        self.export_dir = self.settings.storage_dir / "exports"
        self.export_dir.mkdir(parents=True, exist_ok=True)

    def get_readable_artifact(self, run_id: str, artifact_name: str) -> ReadableArtifactEnvelope:
        formatted = self._format_artifact(run_id, artifact_name)
        return ReadableArtifactEnvelope(
            run_id=run_id,
            artifact_name=artifact_name,
            display_title=formatted.display_title,
            summary_fields=formatted.summary_fields,
            readable_html=formatted.readable_html,
            available_downloads=[
                DownloadOption(
                    label=self._download_label(export_format),
                    format=export_format,
                    filename=self._build_download_filename(formatted.filename_stem, export_format),
                    url=f"/runs/{run_id}/outputs/{artifact_name}/download?format={export_format}",
                )
                for export_format in formatted.available_formats
            ],
        )

    def export_artifact(self, run_id: str, artifact_name: str, export_format: str) -> tuple[Path, str, str]:
        formatted = self._format_artifact(run_id, artifact_name)
        if export_format not in formatted.available_formats:
            raise ValueError(f"Unsupported export format for {artifact_name}: {export_format}")

        target_dir = self.export_dir / run_id
        target_dir.mkdir(parents=True, exist_ok=True)
        filename = self._build_download_filename(formatted.filename_stem, export_format)
        path = target_dir / filename

        if export_format == "docx":
            self._export_script_docx(path=path, run_id=run_id)
            return path, filename, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        if export_format == "md":
            path.write_text(formatted.readable_markdown, encoding="utf-8")
            return path, filename, "text/markdown; charset=utf-8"

        plain_text = self._markdown_to_text(formatted.readable_markdown)
        path.write_text(plain_text, encoding="utf-8")
        return path, filename, "text/plain; charset=utf-8"

    def _format_artifact(self, run_id: str, artifact_name: str) -> FormattedArtifact:
        artifact = self.persistence.get_artifact(run_id, artifact_name)
        project_title = self._resolve_project_title(run_id)
        content = artifact.content
        if artifact_name == "project_evaluator.json":
            return self._format_project_evaluator(content, project_title)
        if artifact_name == "commercial_adapter.json":
            return self._format_commercial_adapter(content, project_title)
        if artifact_name == "episode_planner.json":
            return self._format_episode_planner(content, project_title)
        if artifact_name == "script_writer.json":
            return self._format_script_writer(content, project_title)
        if artifact_name == "qa_growth.json":
            return self._format_qa_growth(content, project_title)
        if artifact_name == "resolved_business_rules.json":
            return self._format_resolved_rules(content, project_title)
        if artifact_name == "novel_ingest.json":
            return self._format_novel_ingest(content, project_title)
        if artifact_name == "ip_decomposer.json":
            return self._format_ip_decomposer(content, project_title)
        if artifact_name == "full_text_readiness_report.json":
            return self._format_full_text_readiness_report(content, project_title)
        return self._format_generic(artifact_name, content, project_title)

    def _format_project_evaluator(self, content: dict[str, Any], project_title: str) -> FormattedArtifact:
        summary_fields = [
            ReadableField(label="是否建议立项", value=self._go_no_go(content.get("go_no_go"))),
            ReadableField(label="适改评分", value=self._score(content.get("adaptation_fit_score"))),
            ReadableField(label="爆款潜力评分", value=self._score(content.get("hit_potential_score"))),
            ReadableField(label="推荐题材", value=self._subgenre(content.get("recommended_subgenre"))),
            ReadableField(label="推荐集数", value=f"{content.get('recommended_episode_count', '-')} 集"),
        ]
        recommendation = str(content.get("recommendation") or "暂无结论。")
        strengths = [str(item) for item in content.get("strengths") or []]
        risks = [str(item) for item in content.get("risks") or []]
        reasons = [str(item) for item in content.get("episode_count_reasoning") or []]
        checks = content.get("hard_gate_result", {}).get("checks") or []
        check_rows = [
            [
                str(item.get("label") or item.get("gate_id") or "-"),
                "通过" if item.get("passed") else "未通过",
                str(item.get("description") or "-"),
            ]
            for item in checks
        ]
        html = "".join(
            [
                self._html_section("简明结论", f"<p>{escape(recommendation)}</p>"),
                self._html_two_column_lists("核心优势", strengths, "核心风险", risks),
                self._html_section("推荐题材与推荐集数理由", self._html_list(reasons)),
                self._html_section("硬门槛检查", self._html_table(["检查项", "结果", "说明"], check_rows)),
            ]
        )
        markdown = "\n\n".join(
            [
                f"# 《{project_title}》立项评估结果",
                "## 简明结论\n" + recommendation,
                "## 核心优势\n" + self._md_list(strengths),
                "## 核心风险\n" + self._md_list(risks),
                "## 推荐题材与推荐集数理由\n" + self._md_list(reasons),
                "## 硬门槛检查\n" + self._md_table(["检查项", "结果", "说明"], check_rows),
            ]
        )
        return FormattedArtifact(
            display_title="立项评估结果",
            summary_fields=summary_fields,
            readable_html=html,
            readable_markdown=markdown,
            filename_stem=f"《{project_title}》_立项评估",
            available_formats=["md", "txt"],
        )

    def _format_commercial_adapter(self, content: dict[str, Any], project_title: str) -> FormattedArtifact:
        strategy = content.get("adaptation_strategy") or {}
        plan = content.get("episode_count_plan") or {}
        summary_fields = [
            ReadableField(label="项目定位", value=str(strategy.get("project_logline") or "暂无")),
            ReadableField(label="目标受众", value=self._audience(strategy.get("target_audience"))),
            ReadableField(label="题材方向", value=self._subgenre(strategy.get("short_drama_subgenre"))),
            ReadableField(label="主关系引擎", value=str(strategy.get("core_relationship_engine") or "暂无")),
            ReadableField(label="推荐集数", value=f"{plan.get('recommended_episode_count', '-')} 集"),
        ]
        html = "".join(
            [
                self._html_section("一页式改编方案摘要", f"<p>{escape(str(strategy.get('project_logline') or '暂无'))}</p>"),
                self._html_section("主情绪循环", self._html_list(strategy.get("primary_emotional_loop") or [])),
                self._html_two_column_lists(
                    "必保留内容",
                    strategy.get("must_keep_elements") or [],
                    "必删改内容",
                    strategy.get("must_cut_elements") or [],
                ),
                self._html_section("前置爽点", self._html_list(strategy.get("frontloaded_payoffs") or [])),
                self._html_section("付费节奏建议", self._html_list(strategy.get("monetization_beats") or [])),
                self._html_section("制作约束", self._html_list(strategy.get("production_constraints") or [])),
                self._html_section("集数方案说明", self._html_list(plan.get("episode_count_reasoning") or [])),
            ]
        )
        markdown = "\n\n".join(
            [
                f"# 《{project_title}》一页式改编方案",
                f"## 项目定位\n{strategy.get('project_logline') or '暂无'}",
                "## 目标受众\n" + self._audience(strategy.get("target_audience")),
                "## 题材方向\n" + self._subgenre(strategy.get("short_drama_subgenre")),
                "## 主关系引擎\n" + str(strategy.get("core_relationship_engine") or "暂无"),
                "## 主情绪循环\n" + self._md_list(strategy.get("primary_emotional_loop") or []),
                "## 必保留内容\n" + self._md_list(strategy.get("must_keep_elements") or []),
                "## 必删改内容\n" + self._md_list(strategy.get("must_cut_elements") or []),
                "## 前置爽点\n" + self._md_list(strategy.get("frontloaded_payoffs") or []),
                "## 付费节奏建议\n" + self._md_list(strategy.get("monetization_beats") or []),
                "## 制作约束\n" + self._md_list(strategy.get("production_constraints") or []),
                "## 集数方案说明\n" + self._md_list(plan.get("episode_count_reasoning") or []),
            ]
        )
        return FormattedArtifact(
            display_title="改编策划结果",
            summary_fields=summary_fields,
            readable_html=html,
            readable_markdown=markdown,
            filename_stem=f"《{project_title}》_改编方案摘要",
            available_formats=["md", "txt"],
        )

    def _format_episode_planner(self, content: dict[str, Any], project_title: str) -> FormattedArtifact:
        season_plan = content.get("season_plan") or {}
        cards = content.get("episode_cards") or []
        paywall_cards = [card for card in cards if card.get("paywall_candidate")]
        top_focus = [f"第 {card.get('episode_no')} 集：{card.get('objective')}" for card in cards[:10]]
        summary_fields = [
            ReadableField(label="总集数", value=f"{len(cards)} 集"),
            ReadableField(label="全季主钩子", value=str(season_plan.get("season_hook") or "暂无")),
            ReadableField(label="节奏阶段数", value=str(len(season_plan.get("act_breaks") or []))),
            ReadableField(
                label="重点付费节点",
                value="、".join(f"第 {card.get('episode_no')} 集" for card in paywall_cards[:8]) or "暂无",
            ),
        ]
        table_rows = [
            [
                f"第 {card.get('episode_no')} 集",
                str(card.get("objective") or ""),
                str(card.get("conflict") or ""),
                str(card.get("new_information") or ""),
                str(card.get("payoff") or ""),
                str(card.get("cliffhanger") or ""),
                "是" if card.get("paywall_candidate") else "否",
            ]
            for card in cards
        ]
        html = "".join(
            [
                self._html_section("全季规划摘要", f"<p>{escape(str(season_plan.get('season_hook') or '暂无'))}</p>"),
                self._html_section("节奏阶段划分", self._html_list(self._merge_stage_lines(season_plan))),
                self._html_section("前 10 集重点", self._html_list(top_focus)),
                self._html_section(
                    "重点付费节点",
                    self._html_list([
                        f"第 {card.get('episode_no')} 集：{card.get('cliffhanger')}"
                        for card in paywall_cards[:10]
                    ]),
                ),
                self._html_section(
                    "分集大纲表",
                    self._html_table(
                        ["集数", "本集目标", "核心冲突", "新增信息", "爽点/回报", "集尾钩子", "是否适合付费"],
                        table_rows,
                        table_class="readable-table wide",
                    ),
                ),
            ]
        )
        markdown = "\n\n".join(
            [
                f"# 《{project_title}》分集大纲",
                "## 全季规划摘要\n" + str(season_plan.get("season_hook") or "暂无"),
                "## 节奏阶段划分\n" + self._md_list(self._merge_stage_lines(season_plan)),
                "## 前 10 集重点\n" + self._md_list(top_focus),
                "## 重点付费节点\n" + self._md_list([
                    f"第 {card.get('episode_no')} 集：{card.get('cliffhanger')}"
                    for card in paywall_cards[:10]
                ]),
                "## 分集大纲表\n" + self._md_table(
                    ["集数", "本集目标", "核心冲突", "新增信息", "爽点/回报", "集尾钩子", "是否适合付费"],
                    table_rows,
                ),
            ]
        )
        return FormattedArtifact(
            display_title="分集规划结果",
            summary_fields=summary_fields,
            readable_html=html,
            readable_markdown=markdown,
            filename_stem=f"《{project_title}》_分集大纲",
            available_formats=["md", "txt"],
        )

    def _format_script_writer(self, content: dict[str, Any], project_title: str) -> FormattedArtifact:
        scripts = content.get("episode_scripts") or []
        scenes = [scene for script in scripts for scene in script.get("scenes") or []]
        dialogue_lines = [
            str(dialogue.get("text") or "")
            for script in scripts
            for scene in script.get("scenes") or []
            for dialogue in scene.get("dialogue") or []
        ]
        avg_scene_count = round(len(scenes) / len(scripts), 1) if scripts else 0
        avg_dialogue_length = round(
            sum(len(line) for line in dialogue_lines) / len(dialogue_lines),
            1,
        ) if dialogue_lines else 0
        exit_hook_rate = round(
            (
                sum(1 for scene in scenes if scene.get("exit_hook")) / len(scenes)
            ) * 100,
            0,
        ) if scenes else 0
        summary_fields = [
            ReadableField(label="剧名", value=f"《{project_title}》"),
            ReadableField(label="已生成集数", value=f"{len(scripts)} 集"),
            ReadableField(label="平均每集场次", value=f"{avg_scene_count} 场"),
            ReadableField(label="平均台词长度", value=f"{avg_dialogue_length} 字"),
            ReadableField(label="场尾悬念覆盖率", value=f"{int(exit_hook_rate)}%"),
        ]

        episode_html: list[str] = []
        episode_markdown = [f"# 《{project_title}》前 10 集剧本"]
        for script in scripts:
            episode_no = script.get("episode_no")
            title = script.get("title") or f"第 {episode_no} 集"
            opening_hook = str(script.get("opening_hook") or "暂无开场抓手。")
            closing_hook = str(script.get("closing_hook") or "暂无本集收口。")
            scene_html: list[str] = []
            scene_md = [f"## 第 {episode_no} 集", f"### 本集标题：{title}", f"开场抓手：{opening_hook}"]
            for scene in script.get("scenes") or []:
                characters = "、".join(scene.get("characters") or [])
                scene_html.append(
                    f"""
                    <div class="script-scene">
                      <h4>场 {escape(str(scene.get('scene_no')))}　场景/地点：{escape(str(scene.get('location') or '未注明'))}</h4>
                      <p><strong>时间：</strong>{escape(str(scene.get('time_of_day') or '未注明'))}</p>
                      <p><strong>天气：</strong>{escape(str(scene.get('weather') or '未注明'))}</p>
                      <p><strong>出场人物：</strong>{escape(characters or '暂无')}</p>
                      <p><strong>场景目的：</strong>{escape(str(scene.get('dramatic_purpose') or '暂无'))}</p>
                      <p><strong>动作描述：</strong>{escape(str(scene.get('action') or '暂无'))}</p>
                      <div class="dialogue-list">
                        {''.join(self._dialogue_html(dialogue) for dialogue in scene.get('dialogue') or [])}
                      </div>
                      <p><strong>场尾悬念：</strong>{escape(str(scene.get('exit_hook') or '暂无'))}</p>
                    </div>
                    """
                )
                scene_md.extend(
                    [
                        f"### 场 {scene.get('scene_no')}｜场景/地点：{scene.get('location') or '未注明'}",
                        f"- 时间：{scene.get('time_of_day') or '未注明'}",
                        f"- 天气：{scene.get('weather') or '未注明'}",
                        f"- 出场人物：{characters or '暂无'}",
                        f"- 场景目的：{scene.get('dramatic_purpose') or '暂无'}",
                        f"- 动作描述：{scene.get('action') or '暂无'}",
                        "对白：",
                        *[
                            f"{dialogue.get('speaker') or '角色'}：{dialogue.get('text') or ''}"
                            for dialogue in scene.get("dialogue") or []
                        ],
                        f"- 场尾悬念：{scene.get('exit_hook') or '暂无'}",
                    ]
                )
            episode_html.append(
                f"""
                <article class="script-episode">
                  <h3>第 {escape(str(episode_no))} 集</h3>
                  <p class="doc-lead"><strong>本集标题：</strong>{escape(str(title))}</p>
                  <p class="doc-lead"><strong>开场抓手：</strong>{escape(opening_hook)}</p>
                  {''.join(scene_html)}
                  <p class="doc-lead"><strong>本集收口：</strong>{escape(closing_hook)}</p>
                </article>
                """
            )
            scene_md.append(f"本集收口：{closing_hook}")
            episode_markdown.append("\n".join(scene_md))

        html = "".join(episode_html) or self._html_section("剧本内容", "<p>暂无剧本内容。</p>")
        markdown = "\n\n".join(episode_markdown)
        return FormattedArtifact(
            display_title="前 10 集剧本",
            summary_fields=summary_fields,
            readable_html=html,
            readable_markdown=markdown,
            filename_stem=f"《{project_title}》_前10集剧本",
            available_formats=["docx", "md", "txt"],
        )

    def _format_qa_growth(self, content: dict[str, Any], project_title: str) -> FormattedArtifact:
        report = content.get("quality_report") or {}
        growth = content.get("growth_package") or {}
        revision_plan = content.get("revision_plan") or {}
        summary_fields = [
            ReadableField(label="总体质量评分", value=self._score(report.get("overall_score"))),
            ReadableField(label="节奏评分", value=self._score(report.get("pacing_score"))),
            ReadableField(label="钩子评分", value=self._score(report.get("hook_density_score"))),
            ReadableField(label="人设一致性评分", value=self._score(report.get("character_consistency_score"))),
            ReadableField(label="付费准备度评分", value=self._score(report.get("monetization_readiness_score"))),
        ]
        recommended_episodes = "、".join(f"第 {item} 集" for item in growth.get("recommended_episodes") or []) or "暂无"
        html = "".join(
            [
                self._html_section(
                    "一页式质检结论",
                    f"<p>整体评分为 {escape(self._score(report.get('overall_score')))}。当前项目最需要优先处理的，是节奏、钩子和付费转化的薄弱项。</p>",
                ),
                self._html_two_column_lists("主要问题", report.get("issues") or [], "修复建议", report.get("fixes") or []),
                self._html_section("标题建议", self._html_list((growth.get("cover_titles") or [])[:12])),
                self._html_section("切片建议", self._html_list((growth.get("clip_points") or [])[:10])),
                self._html_section("重点集推荐", f"<p>{escape(recommended_episodes)}</p>"),
                self._html_section(
                    "修订优先级",
                    self._html_list([
                        f"优先级 {item.get('priority')}：{item.get('issue')} -> {item.get('fix_direction')}"
                        for item in revision_plan.get("items") or []
                    ]),
                ),
            ]
        )
        markdown = "\n\n".join(
            [
                f"# 《{project_title}》质检与增长结论",
                f"## 一页式质检结论\n整体评分为 {self._score(report.get('overall_score'))}。",
                "## 主要问题\n" + self._md_list(report.get("issues") or []),
                "## 修复建议\n" + self._md_list(report.get("fixes") or []),
                "## 标题建议\n" + self._md_list((growth.get("cover_titles") or [])[:12]),
                "## 切片建议\n" + self._md_list((growth.get("clip_points") or [])[:10]),
                "## 重点集推荐\n" + recommended_episodes,
            ]
        )
        return FormattedArtifact(
            display_title="质检增长结果",
            summary_fields=summary_fields,
            readable_html=html,
            readable_markdown=markdown,
            filename_stem=f"《{project_title}》_质检与增长结论",
            available_formats=["md", "txt"],
        )

    def _format_resolved_rules(self, content: dict[str, Any], project_title: str) -> FormattedArtifact:
        summary_fields = [
            ReadableField(label="当前题材", value=self._subgenre(content.get("chosen_subgenre"))),
            ReadableField(label="目标受众", value=self._audience(content.get("target_audience"))),
            ReadableField(label="生效集数", value=f"{content.get('effective_target_length', '-')} 集"),
            ReadableField(label="节奏模板", value=self._season_template(content.get("season_template_id"))),
        ]
        subgenre_rule = content.get("subgenre_rule") or {}
        html = "".join(
            [
                self._html_section(
                    "本次运行规则快照",
                    f"<p>当前项目按 {escape(self._subgenre(content.get('chosen_subgenre')))} 方向执行，目标受众为 {escape(self._audience(content.get('target_audience')))}。</p>",
                ),
                self._html_section("开局硬要求", self._html_list(subgenre_rule.get("mandatory_elements") or [])),
                self._html_section("前置爽点建议", self._html_list(subgenre_rule.get("frontload_payoffs") or [])),
            ]
        )
        markdown = "\n\n".join(
            [
                f"# 《{project_title}》规则快照",
                f"## 当前题材\n{self._subgenre(content.get('chosen_subgenre'))}",
                f"## 目标受众\n{self._audience(content.get('target_audience'))}",
                "## 开局硬要求\n" + self._md_list(subgenre_rule.get("mandatory_elements") or []),
                "## 前置爽点建议\n" + self._md_list(subgenre_rule.get("frontload_payoffs") or []),
            ]
        )
        return FormattedArtifact(
            display_title="规则快照",
            summary_fields=summary_fields,
            readable_html=html,
            readable_markdown=markdown,
            filename_stem=f"《{project_title}》_规则快照",
            available_formats=["md", "txt"],
        )

    def _format_novel_ingest(self, content: dict[str, Any], project_title: str) -> FormattedArtifact:
        manifest = content.get("manifest") or {}
        summary_fields = [
            ReadableField(label="小说标题", value=str(manifest.get("title") or project_title)),
            ReadableField(label="章节数", value=str(manifest.get("total_chapters") or "-")),
            ReadableField(label="候选题材", value="、".join(manifest.get("genre_candidates") or []) or "暂无"),
            ReadableField(label="主角候选", value="、".join(manifest.get("protagonist_candidates") or []) or "暂无"),
        ]
        html = self._html_section(
            "小说导入摘要",
            self._html_list(
                [
                    f"标题：{manifest.get('title') or project_title}",
                    f"章节数：{manifest.get('total_chapters') or '-'}",
                    f"候选题材：{'、'.join(manifest.get('genre_candidates') or []) or '暂无'}",
                    f"主角候选：{'、'.join(manifest.get('protagonist_candidates') or []) or '暂无'}",
                ]
            ),
        )
        markdown = "\n\n".join(
            [
                f"# 《{project_title}》小说导入摘要",
                self._md_list(
                    [
                        f"标题：{manifest.get('title') or project_title}",
                        f"章节数：{manifest.get('total_chapters') or '-'}",
                        f"候选题材：{'、'.join(manifest.get('genre_candidates') or []) or '暂无'}",
                        f"主角候选：{'、'.join(manifest.get('protagonist_candidates') or []) or '暂无'}",
                    ]
                ),
            ]
        )
        return FormattedArtifact(
            display_title="小说导入结果",
            summary_fields=summary_fields,
            readable_html=html,
            readable_markdown=markdown,
            filename_stem=f"《{project_title}》_小说导入摘要",
            available_formats=["md", "txt"],
        )

    def _format_ip_decomposer(self, content: dict[str, Any], project_title: str) -> FormattedArtifact:
        roster = (content.get("character_roster") or {}).get("characters") or []
        events = (content.get("event_table") or {}).get("events") or []
        hooks = (content.get("hook_table") or {}).get("hooks") or []
        summary_fields = [
            ReadableField(label="主要人物数", value=str(len(roster))),
            ReadableField(label="核心事件数", value=str(len(events))),
            ReadableField(label="钩子数", value=str(len(hooks))),
            ReadableField(label="章节块数量", value=str(content.get("chunk_count") or "-")),
            ReadableField(label="覆盖章节", value=str(content.get("covered_chapter_range") or "-")),
            ReadableField(label="全文覆盖", value="已完成" if content.get("full_text_coverage_complete") else "未完成"),
            ReadableField(label="归并稳定", value="已完成" if content.get("global_merge_stable") else "待复核"),
        ]
        html = "".join(
            [
                self._html_section(
                    "全文拆解状态",
                    self._html_list(
                        [
                            f"章节块数量：{content.get('chunk_count') or '-'}",
                            f"覆盖章节范围：{content.get('covered_chapter_range') or '-'}",
                            f"全文覆盖：{'已完成' if content.get('full_text_coverage_complete') else '未完成'}",
                            f"全局归并：{'已稳定' if content.get('global_merge_stable') else '待复核'}",
                        ]
                    ),
                ),
                self._html_section(
                    "人物摘要",
                    self._html_list([
                        f"{item.get('name')}：{item.get('public_identity') or '身份未注明'}"
                        for item in roster[:8]
                    ]),
                ),
                self._html_section(
                    "事件摘要",
                    self._html_list([
                        f"{item.get('title')}：{item.get('summary')}"
                        for item in events[:8]
                    ]),
                ),
            ]
        )
        markdown = "\n\n".join(
            [
                f"# 《{project_title}》原著拆解摘要",
                "## 全文拆解状态\n" + self._md_list(
                    [
                        f"章节块数量：{content.get('chunk_count') or '-'}",
                        f"覆盖章节范围：{content.get('covered_chapter_range') or '-'}",
                        f"全文覆盖：{'已完成' if content.get('full_text_coverage_complete') else '未完成'}",
                        f"全局归并：{'已稳定' if content.get('global_merge_stable') else '待复核'}",
                    ]
                ),
                "## 人物摘要\n" + self._md_list([
                    f"{item.get('name')}：{item.get('public_identity') or '身份未注明'}"
                    for item in roster[:8]
                ]),
                "## 事件摘要\n" + self._md_list([
                    f"{item.get('title')}：{item.get('summary')}"
                    for item in events[:8]
                ]),
            ]
        )
        return FormattedArtifact(
            display_title="原著拆解结果",
            summary_fields=summary_fields,
            readable_html=html,
            readable_markdown=markdown,
            filename_stem=f"《{project_title}》_原著拆解摘要",
            available_formats=["md", "txt"],
        )

    def _format_full_text_readiness_report(self, content: dict[str, Any], project_title: str) -> FormattedArtifact:
        summary_fields = [
            ReadableField(label="是否通过全文门槛", value="已通过" if content.get("gate_passed") else "未通过"),
            ReadableField(label="覆盖章节", value=str(content.get("covered_chapter_range") or "-")),
            ReadableField(label="章节块数量", value=str(content.get("total_chunks") or "-")),
            ReadableField(label="已抽取章节块", value=str(content.get("extracted_chunk_count") or "-")),
            ReadableField(label="主要人物数量", value=str(content.get("major_character_count") or "-")),
            ReadableField(label="高价值事件数量", value=str(content.get("high_value_event_count") or "-")),
        ]
        issue_list = [str(item) for item in content.get("gate_issues") or []]
        low_confidence_chunks = [str(item) for item in content.get("low_confidence_chunk_ids") or []]
        html = "".join(
            [
                self._html_section(
                    "全文理解门槛结论",
                    self._html_list(
                        [
                            f"门槛结果：{'已通过' if content.get('gate_passed') else '未通过'}",
                            f"推荐结论：{content.get('recommendation') or '暂无'}",
                            f"覆盖章节范围：{content.get('covered_chapter_range') or '-'}",
                            f"章节块数量：{content.get('total_chunks') or '-'}",
                            f"已抽取章节块：{content.get('extracted_chunk_count') or '-'}",
                            f"全文覆盖：{'已完成' if content.get('full_text_coverage_complete') else '未完成'}",
                            f"全局归并：{'已稳定' if content.get('global_merge_stable') else '待复核'}",
                        ]
                    ),
                ),
                self._html_two_column_lists(
                    "未通过原因",
                    issue_list or ["当前无阻断问题"],
                    "低置信度章节块",
                    low_confidence_chunks or ["当前无低置信度章节块"],
                ),
            ]
        )
        markdown = "\n\n".join(
            [
                f"# 《{project_title}》全文理解合格报告",
                "## 全文理解门槛结论\n"
                + self._md_list(
                    [
                        f"门槛结果：{'已通过' if content.get('gate_passed') else '未通过'}",
                        f"推荐结论：{content.get('recommendation') or '暂无'}",
                        f"覆盖章节范围：{content.get('covered_chapter_range') or '-'}",
                        f"章节块数量：{content.get('total_chunks') or '-'}",
                        f"已抽取章节块：{content.get('extracted_chunk_count') or '-'}",
                        f"全文覆盖：{'已完成' if content.get('full_text_coverage_complete') else '未完成'}",
                        f"全局归并：{'已稳定' if content.get('global_merge_stable') else '待复核'}",
                    ]
                ),
                "## 未通过原因\n" + self._md_list(issue_list or ["当前无阻断问题"]),
                "## 低置信度章节块\n" + self._md_list(low_confidence_chunks or ["当前无低置信度章节块"]),
            ]
        )
        return FormattedArtifact(
            display_title="全文理解合格报告",
            summary_fields=summary_fields,
            readable_html=html,
            readable_markdown=markdown,
            filename_stem=f"《{project_title}》_全文理解合格报告",
            available_formats=["md", "txt"],
        )

    def _format_generic(self, artifact_name: str, content: Any, project_title: str) -> FormattedArtifact:
        readable_text = (
            str(content)
            if not isinstance(content, dict)
            else json.dumps(content, ensure_ascii=False, indent=2)
        )
        html = self._html_section(
            "整理结果",
            "<p>这个产物暂未提供专门整理版，请在下方技术详情中查看原始结构化结果。</p>",
        )
        markdown = f"# 《{project_title}》{ARTIFACT_TITLES.get(artifact_name, artifact_name)}\n\n{readable_text}"
        return FormattedArtifact(
            display_title=ARTIFACT_TITLES.get(artifact_name, artifact_name),
            summary_fields=[],
            readable_html=html,
            readable_markdown=markdown,
            filename_stem=f"《{project_title}》_{ARTIFACT_TITLES.get(artifact_name, artifact_name)}",
            available_formats=["md", "txt"],
        )

    def _export_script_docx(self, *, path: Path, run_id: str) -> None:
        from docx import Document

        script_content = self.persistence.get_artifact(run_id, "script_writer.json").content
        project_title = self._resolve_project_title(run_id)
        scripts = script_content.get("episode_scripts") or []

        document = Document()
        document.add_heading(f"《{project_title}》前10集剧本", level=0)
        for script in scripts:
            episode_no = script.get("episode_no")
            document.add_heading(f"第 {episode_no} 集", level=1)
            document.add_paragraph(f"本集标题：{script.get('title') or f'第 {episode_no} 集'}")
            document.add_paragraph(f"开场抓手：{script.get('opening_hook') or '暂无'}")
            for scene in script.get("scenes") or []:
                document.add_heading(
                    f"场 {scene.get('scene_no')}｜场景/地点：{scene.get('location') or '未注明'}",
                    level=2,
                )
                document.add_paragraph(f"时间：{scene.get('time_of_day') or '未注明'}")
                document.add_paragraph(f"天气：{scene.get('weather') or '未注明'}")
                document.add_paragraph(f"出场人物：{'、'.join(scene.get('characters') or []) or '暂无'}")
                document.add_paragraph(f"场景目的：{scene.get('dramatic_purpose') or '暂无'}")
                document.add_paragraph(f"动作描述：{scene.get('action') or '暂无'}")
                for dialogue in scene.get("dialogue") or []:
                    document.add_paragraph(
                        f"{dialogue.get('speaker') or '角色'}：{dialogue.get('text') or ''}"
                    )
                document.add_paragraph(f"场尾悬念：{scene.get('exit_hook') or '暂无'}")
            document.add_paragraph(f"本集收口：{script.get('closing_hook') or '暂无'}")
        document.save(path)

    @staticmethod
    def _dialogue_html(dialogue: dict[str, Any]) -> str:
        return (
            f"<p class=\"dialogue-row\"><span class=\"speaker\">{escape(str(dialogue.get('speaker') or '角色'))}</span>"
            f"：{escape(str(dialogue.get('text') or ''))}</p>"
        )

    @staticmethod
    def _html_section(title: str, body_html: str) -> str:
        return f"<section class=\"readable-section\"><h3>{escape(title)}</h3>{body_html}</section>"

    def _html_two_column_lists(
        self,
        left_title: str,
        left_items: list[str],
        right_title: str,
        right_items: list[str],
    ) -> str:
        return (
            "<div class=\"readable-columns\">"
            f"{self._html_section(left_title, self._html_list(left_items))}"
            f"{self._html_section(right_title, self._html_list(right_items))}"
            "</div>"
        )

    @staticmethod
    def _html_list(items: list[str]) -> str:
        if not items:
            return "<p>暂无。</p>"
        return "<ul class=\"readable-list\">" + "".join(
            f"<li>{escape(str(item))}</li>" for item in items
        ) + "</ul>"

    @staticmethod
    def _html_table(columns: list[str], rows: list[list[str]], table_class: str = "readable-table") -> str:
        if not rows:
            return "<p>暂无。</p>"
        head = "".join(f"<th>{escape(column)}</th>" for column in columns)
        body = "".join(
            "<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in row) + "</tr>"
            for row in rows
        )
        return (
            f"<div class=\"table-wrap\"><table class=\"{escape(table_class)}\">"
            f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"
        )

    @staticmethod
    def _md_list(items: list[str]) -> str:
        if not items:
            return "- 暂无"
        return "\n".join(f"- {item}" for item in items)

    @staticmethod
    def _md_table(columns: list[str], rows: list[list[str]]) -> str:
        if not rows:
            return "| 暂无 |\n| --- |\n| 暂无 |"
        header = "| " + " | ".join(columns) + " |"
        separator = "| " + " | ".join(["---"] * len(columns)) + " |"
        body = "\n".join(
            "| " + " | ".join(str(cell).replace("\n", " / ") for cell in row) + " |"
            for row in rows
        )
        return "\n".join([header, separator, body])

    @staticmethod
    def _merge_stage_lines(season_plan: dict[str, Any]) -> list[str]:
        act_breaks = season_plan.get("act_breaks") or []
        escalation = season_plan.get("escalation_curve") or []
        merged: list[str] = []
        for index, act_break in enumerate(act_breaks):
            curve = escalation[index] if index < len(escalation) else ""
            merged.append(f"{act_break}：{curve}".strip("："))
        return merged or ["暂无阶段说明"]

    @staticmethod
    def _download_label(export_format: str) -> str:
        return {
            "docx": "导出 Word 文档",
            "md": "导出 Markdown",
            "txt": "导出文本文档",
        }.get(export_format, f"导出 {export_format}")

    @staticmethod
    def _build_download_filename(filename_stem: str, export_format: str) -> str:
        safe_stem = re.sub(r"[<>:\"/\\\\|?*]+", "_", filename_stem).strip()
        return f"{safe_stem}.{export_format}"

    @staticmethod
    def _score(value: Any) -> str:
        if value in {None, ""}:
            return "-"
        return f"{float(value):.2f}"

    @staticmethod
    def _subgenre(value: Any) -> str:
        if not value:
            return "未识别"
        return SUBGENRE_LABELS.get(str(value), str(value))

    @staticmethod
    def _audience(value: Any) -> str:
        if not value:
            return "未识别"
        return AUDIENCE_LABELS.get(str(value), str(value))

    @staticmethod
    def _go_no_go(value: Any) -> str:
        if not value:
            return "待评估"
        return GO_NO_GO_LABELS.get(str(value), str(value))

    @staticmethod
    def _season_template(value: Any) -> str:
        if not value:
            return "未指定"
        return SEASON_TEMPLATE_LABELS.get(str(value), str(value))

    def _resolve_project_title(self, run_id: str) -> str:
        run = self.persistence.get_run(run_id)
        novel_row = self.persistence.get_novel_row(run.novel_id)
        if novel_row:
            manifest_json = novel_row["manifest_json"]
            if manifest_json:
                manifest = json.loads(manifest_json)
                title = manifest.get("title")
                if title:
                    return str(title)
            original_filename = novel_row["original_filename"]
            if original_filename:
                return Path(str(original_filename)).stem
        return run.novel_id

    @staticmethod
    def _markdown_to_text(markdown: str) -> str:
        text = re.sub(r"^#{1,6}\s*", "", markdown, flags=re.MULTILINE)
        text = text.replace("**", "")
        text = re.sub(
            r"^\|\s*(.*?)\s*\|$",
            lambda match: " | ".join(segment.strip() for segment in match.group(1).split("|")),
            text,
            flags=re.MULTILINE,
        )
        text = re.sub(r"^- ", "• ", text, flags=re.MULTILINE)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip() + "\n"
