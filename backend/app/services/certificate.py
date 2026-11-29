"""证书制作领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

跨模块联动：
  - 登记颁发必须关联把该奖项列为“已交付”的颁奖处理回执，不能绕过颁奖办理直接领件
  - 被更正作废的证书不能再次颁发，同一届赛事只允许一份当前冠军证
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class CertificateService(BaseModuleService):
    MODULE = "certificate"
    ENTITY = "证书单"
    OPERATION_TERM = "审核证书"
    LIST_FIELDS = [
        "获奖队伍", "证书类型", "颁发日期", "印制数量", "颁发状态", "设计稿", "发放记录",
        "关联赛事", "排名快照", "处理回次", "颁奖回执", "备注说明",
    ]
    REQUIRED_FIELDS = ["获奖队伍", "证书类型", "颁发日期"]
    STATUS_ORDER = ["草稿", "待审核", "已制作", "已颁发"]
    ACTION_RULES = {"审核证书": "已制作", "加印制作": "待审核", "登记颁发": "已颁发"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action != "登记颁发":
            return super().run_action(entry_id, action)
        return self._issue(entry)

    def _issue(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """登记颁发统一走颁奖办理：校验证书与回执的关联，禁止两名冠军都领件。"""
        from app.services.award import award_service

        item_id = entry.get("颁奖奖项id")
        if item_id in (None, ""):
            return None, "证书单没有关联颁奖办理记录，不能登记颁发；请先从颁奖处理回执核对后领件"
        result = award_service.issue_item(int(item_id))
        if not result.get("ok"):
            return None, str(result.get("message", "登记颁发失败"))
        return entry, str(result["message"])
