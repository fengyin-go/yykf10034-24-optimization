"""跨模块数据流编排测试。

测试所有 8 条数据流：
  1. complete_tournament_round  - 完整轮次编排
  2. handle_protest_full        - 完整申诉处理
  3. team_registration          - 队伍注册全流程
  4. venue_booking_check        - 场地冲突检测
  5. doping_investigation       - 兴奋剂调查
  6. score_to_ranking_sync      - 成绩排名同步
  7. match_day_orchestration    - 比赛日编排
  8. tournament_closeout        - 赛事闭幕归档
"""
from __future__ import annotations

import pytest

from app.services.data_flow import (
    flow_complete_tournament_round,
    flow_handle_protest_full,
    flow_team_registration,
    flow_venue_booking_check,
    flow_doping_investigation,
    flow_score_to_ranking_sync,
    flow_match_day_orchestration,
    flow_tournament_closeout,
    list_flows,
    execute_flow,
    FLOW_REGISTRY,
)


class TestDataFlowRegistry:
    """数据流注册表测试。"""

    def test_all_flows_registered(self):
        """所有流速返回 8 条。"""
        flows = list_flows()
        assert len(flows) == 8, "应有 8 条数据流"

    def test_flow_names_unique(self):
        """数据流名称不重复。"""
        flows = list_flows()
        names = [f["name"] for f in flows]
        assert len(names) == len(set(names))

    def test_execute_flow_by_name(self):
        """按名称执行数据流。"""
        for flow_name in list(FLOW_REGISTRY.keys()):
            result = execute_flow(flow_name)
            assert "error" not in result, f"数据流 {flow_name} 执行不应有错误"
            assert result["flow"] == flow_name
            assert "steps" in result
            assert "summary" in result
            assert "timestamp" in result

    def test_unknown_flow_returns_error(self):
        """未知数据流返回错误信息。"""
        result = execute_flow("non_existent_flow")
        assert "error" in result
        assert "available" in result


class TestCompleteTournamentRound:
    """数据流1：完整轮次编排。"""

    def test_execution_produces_steps(self):
        """执行应产生步骤记录。"""
        result = flow_complete_tournament_round()
        assert result["flow"] == "complete_tournament_round"
        assert len(result["steps"]) >= 2
        assert "summary" in result

    def test_summary_has_expected_fields(self):
        """摘要应包含预期字段。"""
        result = flow_complete_tournament_round()
        summary = result["summary"]
        assert "schedule_confirmed" in summary
        assert "scores_confirmed" in summary


class TestHandleProtestFull:
    """数据流2：完整申诉处理。"""

    def test_execution_produces_steps(self):
        """执行应包含受理、调查、裁决步骤。"""
        result = flow_handle_protest_full()
        assert result["flow"] == "handle_protest_full"
        assert len(result["steps"]) >= 2

    def test_summary_has_verdict(self):
        """摘要应有裁决信息。"""
        result = flow_handle_protest_full()
        if result["summary"].get("result") != "skipped":
            assert "verdict" in result["summary"]


class TestTeamRegistration:
    """数据流3：队伍注册全流程。"""

    def test_execution_produces_steps(self):
        """执行应包含审核、报到步骤。"""
        result = flow_team_registration()
        assert result["flow"] == "team_registration"
        assert len(result["steps"]) >= 2

    def test_summary_has_team_status(self):
        """摘要应有队伍状态。"""
        result = flow_team_registration()
        assert "team_qualified" in result["summary"]


class TestVenueBookingCheck:
    """数据流4：场地冲突检测。"""

    def test_execution_produces_steps(self):
        """执行应包含预定、扫描步骤。"""
        result = flow_venue_booking_check()
        assert result["flow"] == "venue_booking_check"
        assert len(result["steps"]) >= 1


class TestDopingInvestigation:
    """数据流5：兴奋剂调查。"""

    def test_execution_produces_steps(self):
        """执行应包含审核、冻结、复查步骤。"""
        result = flow_doping_investigation()
        assert result["flow"] == "doping_investigation"
        assert len(result["steps"]) >= 2


class TestScoreToRankingSync:
    """数据流6：成绩排名同步。"""

    def test_execution_produces_steps(self):
        """执行应包含成绩确认、排名检查步骤。"""
        result = flow_score_to_ranking_sync()
        assert result["flow"] == "score_to_ranking_sync"
        assert len(result["steps"]) >= 1

    def test_summary_has_counts(self):
        """摘要应有计数信息。"""
        result = flow_score_to_ranking_sync()
        assert "scores_confirmed" in result["summary"]
        assert "pending_rankings" in result["summary"]


class TestMatchDayOrchestration:
    """数据流7：比赛日编排。"""

    def test_execution_produces_steps(self):
        """执行应包含赛程、裁判、直播、场地步骤。"""
        result = flow_match_day_orchestration()
        assert result["flow"] == "match_day_orchestration"
        assert len(result["steps"]) >= 3

    def test_summary_has_counts(self):
        """摘要应有各模块统计。"""
        result = flow_match_day_orchestration()
        summary = result["summary"]
        assert "schedules_confirmed" in summary
        assert "referees_assigned" in summary


class TestTournamentCloseout:
    """数据流8：赛事闭幕归档。"""

    def test_execution_produces_steps(self):
        """执行应包含排名、证书、闭幕步骤。"""
        result = flow_tournament_closeout()
        assert result["flow"] == "tournament_closeout"
        assert len(result["steps"]) >= 2

    def test_summary_has_counts(self):
        """摘要应有各模块统计。"""
        result = flow_tournament_closeout()
        summary = result["summary"]
        assert "rankings_published" in summary
        assert "batches" in summary
        assert "certificates_delivered" in summary
        assert "events_closed" in summary


class TestAllFlowsIntegration:
    """所有数据流集成测试。"""

    def test_all_flows_execute_without_error(self):
        """所有 8 条数据流都应正常执行。"""
        for flow_func in FLOW_REGISTRY.values():
            result = flow_func()
            assert "error" not in result, f"数据流执行出错: {result.get('error', '')}"
            assert "flow" in result
            assert "steps" in result
            assert "summary" in result