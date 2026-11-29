"""赛事收尾颁奖办理领域服务。

围绕“同一届赛事的已确认排名 → 闭幕批量制证 → 印房开印 → 颁奖处理回执 → 登记颁发”
这一条链路，集中处理批次、印件、开印工单和回执的续办逻辑：

  - 一次提交多份同届奖项，跨赛事或未确认排名直接拦下
  - 每份奖项对应一张开印工单；工单可以停印、复用、续接，已出印的旧件转为待交回废件
  - 更正冠军时保留旧件现场：未出纸的工单停印并复用给新印件，已出纸的旧件登记废件
  - 回执按回次留档，逐条区分已交付 / 待复核 / 未办理；失败件可重试，旧回条不改写
  - 登记颁发必须能关联到把该奖项列为“已交付”的颁奖处理回执
  - 同一届赛事只允许一份当前有效的冠军证在颁发窗口领件
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

# ── 状态常量 ────────────────────────────────────────────────
BATCH_SUBMITTED = "已提交"
BATCH_PROCESSING = "办理中"
BATCH_PARTIAL = "部分完成"
BATCH_DONE = "已完成"
BATCH_CORRECTED = "已更正"

ITEM_PENDING = "待办理"
ITEM_DELIVERED = "已交付"
ITEM_REVIEW = "待复核"
ITEM_FAILED = "办理失败"
ITEM_CORRECTED = "已更正"
ITEM_ISSUED = "已颁发"

ORDER_PENDING = "待开印"
ORDER_PRINTING = "已开印"
ORDER_STOPPED = "已停印"
ORDER_PRINTED = "已出印"
ORDER_DELIVERED = "已交付"
ORDER_FAILED = "已失败"
ORDER_RETURNED = "废件已交回"

RECEIPT_DELIVERED = "已交付"
RECEIPT_REVIEW = "待复核"
RECEIPT_UNPROCESSED = "未办理"

ACTIVE_ITEM_STATUSES = {ITEM_PENDING, ITEM_DELIVERED, ITEM_REVIEW, ITEM_FAILED, ITEM_ISSUED}
CLOSED_ITEM_STATUSES = {ITEM_CORRECTED}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _try_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _next_id(module: str) -> int:
    return max((_try_int(row.get("id")) for row in store.rows(module)), default=0) + 1


def _event_by_name(event_name: str) -> dict[str, Any] | None:
    for row in store.rows("event"):
        if str(row.get("赛事名称", "")) == event_name:
            return row
    return None


def _resolve_event(event: str | int | None, rankings: list[dict[str, Any]]) -> str:
    """确定本届赛事名称：优先用显式参数，否则要求所有排名同属一届。"""
    if event not in (None, ""):
        if isinstance(event, int) or str(event).isdigit():
            row = store.find("event", int(event))
            if row is not None:
                return str(row.get("赛事名称", ""))
        return str(event)

    names = {str(row.get("关联赛事", "")).strip() for row in rankings}
    names.discard("")
    if len(names) == 1:
        return names.pop()
    if len(names) > 1:
        return ""  # 由调用方给出跨赛事错误
    return ""


def _rank_label(rank: int) -> str:
    return {1: "冠军", 2: "亚军", 3: "季军"}.get(rank, f"第{rank}名")


def _certificate_type(rank: int) -> str:
    return {1: "冠军证书", 2: "亚军证书", 3: "季军证书"}.get(rank, "名次证书")


def _ranking_snapshot(ranking: dict[str, Any]) -> str:
    rank = _try_int(ranking.get("排名"))
    return (
        f"{_rank_label(rank)}（第{ranking.get('排名', '—')}名）"
        f" / {ranking.get('总积分', '—')}分"
        f" / {ranking.get('队伍名称', '—')}"
        f" / 统计于 {ranking.get('统计时间', '—')}"
    )


class AwardService:
    """颁奖收尾服务：批次、印件、工单、回执、颁发的唯一写入口。"""

    # ──────────────────────────────────────────────────────
    # 查询
    # ──────────────────────────────────────────────────────
    def list_batches(self, event: str | None = None, status: str | None = None) -> dict[str, Any]:
        rows = list(store.rows("award_batch"))
        if event:
            rows = [row for row in rows if str(row.get("关联赛事", "")) == event]
        if status:
            rows = [row for row in rows if str(row.get("status", "")) == status]
        items = [self._batch_summary(row) for row in rows]
        return {"ok": True, "items": items, "total": len(items)}

    def get_batch(self, batch_id: int) -> dict[str, Any]:
        batch = store.find("award_batch", batch_id)
        if batch is None:
            return {"ok": False, "message": f"颁奖批次 {batch_id} 不存在"}
        items = self._batch_items(batch_id)
        latest = self._latest_receipt(batch_id)
        return {
            "ok": True,
            "batch": batch,
            "items": [self._enrich_item(item) for item in items],
            "receipt": latest,
            "重开核对": self._reopen_checklist(items),
            "summary": self._batch_summary(batch, items=items),
        }

    def list_items(self, event: str | None = None, batch_id: int | None = None) -> dict[str, Any]:
        rows = list(store.rows("award_item"))
        if event:
            rows = [row for row in rows if str(row.get("关联赛事", "")) == event]
        if batch_id is not None:
            rows = [row for row in rows if _try_int(row.get("批次id")) == batch_id]
        items = [self._enrich_item(row) for row in rows]
        return {"ok": True, "items": items, "total": len(items)}

    def get_item(self, item_id: int) -> dict[str, Any]:
        item = store.find("award_item", item_id)
        if item is None:
            return {"ok": False, "message": f"奖项印件 {item_id} 不存在"}
        return {"ok": True, "item": self._enrich_item(item)}

    def list_receipts(self, batch_id: int) -> dict[str, Any]:
        rows = [
            row for row in store.rows("award_receipt")
            if _try_int(row.get("批次id")) == batch_id
        ]
        rows.sort(key=lambda row: _try_int(row.get("回次")))
        rows = [self._enrich_receipt(row) for row in rows]
        return {"ok": True, "items": rows, "total": len(rows), "latest": rows[-1] if rows else None}

    def get_receipt(self, batch_id: int, round_no: int | None = None) -> dict[str, Any]:
        receipts = self.list_receipts(batch_id)["items"]
        if round_no is None:
            if not receipts:
                return {"ok": False, "message": f"批次 {batch_id} 还没有颁奖处理回执"}
            return {"ok": True, "receipt": receipts[-1]}
        for receipt in receipts:
            if _try_int(receipt.get("回次")) == round_no:
                return {"ok": True, "receipt": receipt}
        return {"ok": False, "message": f"批次 {batch_id} 第 {round_no} 回次回执不存在"}

    def list_orders(
        self,
        event: str | None = None,
        status: str | None = None,
        needs_printing: bool | None = None,
    ) -> dict[str, Any]:
        rows = list(store.rows("print_order"))
        if event:
            rows = [row for row in rows if str(row.get("关联赛事", "")) == event]
        if status:
            rows = [row for row in rows if str(row.get("status", "")) == status]
        enriched = [self._enrich_order(row) for row in rows]
        if needs_printing is not None:
            enriched = [row for row in enriched if bool(row["是否还需出印"]) is needs_printing]
        return {"ok": True, "items": enriched, "total": len(enriched)}

    def get_order(self, order_id: int) -> dict[str, Any]:
        order = store.find("print_order", order_id)
        if order is None:
            return {"ok": False, "message": f"开印工单 {order_id} 不存在"}
        return {"ok": True, "order": self._enrich_order(order)}

    def pending_issues(self, event: str | None = None) -> dict[str, Any]:
        """当前可登记颁发的印件：排除更正旧件，冠军证只保留一份当前有效。"""
        rows = [
            row for row in store.rows("award_item")
            if row.get("当前有效") and str(row.get("status", "")) == ITEM_DELIVERED
        ]
        if event:
            rows = [row for row in rows if str(row.get("关联赛事", "")) == event]

        items: list[dict[str, Any]] = []
        champion_by_event: dict[str, int | None] = {}
        for row in rows:
            event_name = str(row.get("关联赛事", ""))
            if event_name not in champion_by_event:
                champion_by_event[event_name] = self._current_champion_item_id(event_name)
            champion_id = champion_by_event[event_name]
            enriched = self._enrich_item(row)
            is_champion = _try_int(row.get("名次")) == 1
            enriched["当前冠军证"] = bool(is_champion and _try_int(row.get("id")) == champion_id)
            if is_champion and not enriched["当前冠军证"]:
                # 同一届出现第二份冠军印件时，颁发窗口只认一份。
                enriched["可登记颁发"] = False
                enriched["备注说明"] = "本届已有另一份当前冠军证，本件不可在颁发窗口领件"
            items.append(enriched)

        champion = next((item for item in items if item.get("当前冠军证")), None)
        return {
            "ok": True,
            "items": items,
            "total": len(items),
            "champion": champion,
            "summary": {
                "可登记颁发": sum(1 for item in items if item["可登记颁发"]),
                "当前冠军证": champion["id"] if champion else None,
            },
        }

    def summary(self, event: str | None = None) -> dict[str, Any]:
        batches = self.list_batches(event=event)["items"]
        orders = self.list_orders(event=event)["items"]
        pending = self.pending_issues(event=event)
        return {
            "ok": True,
            "event": event,
            "batch_count": len(batches),
            "print_orders": len(orders),
            "needs_printing": sum(1 for order in orders if order["是否还需出印"]),
            "pending_issue": sum(1 for item in pending["items"] if item["可登记颁发"]),
            "champion": pending["champion"],
            "batches": batches,
        }

    # ──────────────────────────────────────────────────────
    # 批次提交与办理
    # ──────────────────────────────────────────────────────
    def submit_batch(
        self,
        *,
        event: str | int | None = None,
        ranking_ids: list[int] | None = None,
        remark: str | None = None,
        submitted_by: str = "赛事经理",
    ) -> dict[str, Any]:
        """多选同届已确认排名，一次提交制证并生成回执。"""
        if ranking_ids is None:
            if not event:
                return {"ok": False, "message": "提交制证批次需要指定赛事，或提供奖项排名"}
            event_name = _resolve_event(event, [])
            # 同一名次可能有多条历史已确认排名（如申诉更正后的新排名），
            # 按一届赛事送制证时取最新确认的一条，避免同一名次重复制证。
            latest_by_rank: dict[int, dict[str, Any]] = {}
            for row in store.rows("ranking"):
                if (str(row.get("关联赛事", "")) != event_name
                        or str(row.get("status", "")) != "已确认"):
                    continue
                rank = _try_int(row.get("排名"))
                current = latest_by_rank.get(rank)
                if current is None or _try_int(row.get("id")) > _try_int(current.get("id")):
                    latest_by_rank[rank] = row
            ranking_ids = [
                _try_int(row.get("id")) for _, row in sorted(latest_by_rank.items())
            ]
            if not ranking_ids:
                return {"ok": False, "message": f"赛事「{event_name}」没有已确认排名可制证"}

        ranking_ids = [_try_int(rid) for rid in ranking_ids]
        if not ranking_ids:
            return {"ok": False, "message": "请至少选择一个奖项"}
        if len(ranking_ids) != len(set(ranking_ids)):
            return {"ok": False, "message": "同一奖项不能在一个批次里重复选择"}

        rankings: list[dict[str, Any]] = []
        missing: list[int] = []
        for rid in ranking_ids:
            row = store.find("ranking", rid)
            if row is None:
                missing.append(rid)
            else:
                rankings.append(row)
        if missing:
            return {"ok": False, "message": f"排名单不存在：{missing}"}

        event_name = _resolve_event(event, rankings)
        if not event_name:
            return {
                "ok": False,
                "message": "跨赛事提交制证被拦下：所选奖项不属于同一届赛事",
                "details": [
                    f"#{row['id']} {row.get('队伍名称', '')}（{row.get('关联赛事', '')}）"
                    for row in rankings
                ],
            }

        foreign = [
            row for row in rankings
            if str(row.get("关联赛事", "")) != event_name
        ]
        if foreign:
            return {
                "ok": False,
                "message": (
                    f"跨赛事提交制证被拦下：批次只接受「{event_name}」的奖项，"
                    f"以下排名属于其他赛事："
                    + "；".join(
                        f"#{row['id']} {row.get('队伍名称', '')}（{row.get('关联赛事', '')}）"
                        for row in foreign
                    )
                ),
                "details": [str(row.get("关联赛事", "")) for row in foreign],
            }

        unconfirmed = [row for row in rankings if str(row.get("status", "")) != "已确认"]
        if unconfirmed:
            return {
                "ok": False,
                "message": (
                    "只处理本届已确认排名，以下排名尚未确认："
                    + "；".join(
                        f"#{row['id']} {row.get('队伍名称', '')}（{row.get('status', '')}）"
                        for row in unconfirmed
                    )
                ),
            }

        # 同一份排名只允许在一个有效批次里办理；更正会显式作废旧件后再提交。
        duplicate = []
        for row in rankings:
            for item in store.rows("award_item"):
                if (not item.get("当前有效")
                        or _try_int(item.get("排名单id")) != _try_int(row.get("id"))):
                    continue
                if str(item.get("status", "")) in CLOSED_ITEM_STATUSES:
                    continue
                duplicate.append(
                    f"#{row['id']} {row.get('队伍名称', '')} 已在批次 {item.get('批次id')} 办理"
                )
        if duplicate:
            return {"ok": False, "message": "；".join(duplicate)}

        # 冠军证书本届只能有一份当前有效，另一份必须走“更正”而不是新批次。
        champion_rows = [row for row in rankings if _try_int(row.get("排名")) == 1]
        if len(champion_rows) > 1:
            return {
                "ok": False,
                "message": "同一批次只能提交一份冠军排名，请先核对本届冠军",
            }
        if champion_rows:
            existing_champion = self._current_champion_item_id(event_name)
            if existing_champion is not None:
                return {
                    "ok": False,
                    "message": (
                        f"本届已有当前有效的冠军印件（奖项 {existing_champion}），"
                        "冠军变更请使用更正办理，不能另开批次"
                    ),
                }

        batch = {
            "id": _next_id("award_batch"),
            "关联赛事": event_name,
            "赛事id": (event if isinstance(event, int) else None),
            "status": BATCH_SUBMITTED,
            "回次": 1,
            "提交人": submitted_by,
            "提交时间": _now(),
            "备注说明": remark or f"{event_name} 闭幕批量制证",
        }
        store.rows("award_batch").append(batch)

        rankings.sort(key=lambda row: _try_int(row.get("排名")))
        for ranking in rankings:
            rank = _try_int(ranking.get("排名"))
            item = {
                "id": _next_id("award_item"),
                "批次id": batch["id"],
                "关联赛事": event_name,
                "奖项名称": _rank_label(rank),
                "证书类型": _certificate_type(rank),
                "排名单id": _try_int(ranking.get("id")),
                "队伍名称": str(ranking.get("队伍名称", "")),
                "名次": str(ranking.get("排名", "")),
                "总积分": str(ranking.get("总积分", "")),
                "排名快照": _ranking_snapshot(ranking),
                "status": ITEM_PENDING,
                "当前有效": True,
                "处理回次": 1,
                "交付回次": None,
                "印件工单id": None,
                "关联证书id": None,
                "更正自": None,
                "更正去向": None,
                "备注说明": "",
            }
            store.rows("award_item").append(item)
            order = self._create_order(item, batch, round_no=1)
            item["印件工单id"] = order["id"]

        receipt = self._make_receipt(batch, self._batch_items(batch["id"]))
        batch["status"] = BATCH_PROCESSING
        return {
            "ok": True,
            "message": f"已提交 {len(rankings)} 份奖项，生成 {len(rankings)} 张开印工单，等待印房出印",
            "batch": batch,
            "items": [
                self._enrich_item(item) for item in self._batch_items(batch["id"])
            ],
            "receipt": receipt,
        }

    def process_batch(self, batch_id: int, item_ids: list[int] | None = None) -> dict[str, Any]:
        """办理/续办批次：对未交付件出印并交付，失败件可以在这里重试。"""
        batch = store.find("award_batch", batch_id)
        if batch is None:
            return {"ok": False, "message": f"颁奖批次 {batch_id} 不存在"}

        target_ids = {_try_int(i) for i in (item_ids or [])}
        candidates = [
            item for item in self._batch_items(batch_id)
            if item.get("当前有效") and str(item.get("status", "")) in {
                ITEM_PENDING, ITEM_FAILED, ITEM_REVIEW,
            }
            and (not target_ids or _try_int(item.get("id")) in target_ids)
        ]
        if not candidates:
            receipt = self._latest_receipt(batch_id)
            return {
                "ok": True,
                "message": "没有需要继续办理的印件",
                "batch": batch,
                "items": [self._enrich_item(item) for item in self._batch_items(batch_id)],
                "receipt": receipt,
            }

        round_no = _try_int(batch.get("回次")) + 1
        batch["回次"] = round_no
        handled: list[str] = []
        for item in candidates:
            item["处理回次"] = round_no
            order = store.find("print_order", _try_int(item.get("印件工单id")))
            if order is None or str(order.get("status", "")) in {
                ORDER_STOPPED, ORDER_FAILED, ORDER_RETURNED,
            }:
                order = self._replacement_order(item, batch, order, round_no)
                item["印件工单id"] = order["id"]

            if str(order.get("status", "")) in {ORDER_PRINTED, ORDER_DELIVERED}:
                self._deliver_item(item, order, batch, round_no)
                handled.append(f"{item['队伍名称']} 从原工单 {order['id']} 续办交付")
                continue

            if str(order.get("status", "")) in {ORDER_PENDING, ORDER_PRINTING}:
                order["status"] = ORDER_PRINTED
                order["已出印数量"] = _try_int(order.get("印制数量"))
                order["出印时间"] = _now()
                self._deliver_item(item, order, batch, round_no)
                handled.append(f"{item['队伍名称']} 已出印并交付（工单 {order['id']}）")
                continue

            item["status"] = ITEM_FAILED
            item["备注说明"] = f"工单 {order['id']} 状态 {order.get('status')}，无法出印"
            handled.append(f"{item['队伍名称']} 办理失败，等待重试")

        receipt = self._make_receipt(batch, self._batch_items(batch_id))
        self._refresh_batch_status(batch)
        return {
            "ok": True,
            "message": "；".join(handled) if handled else "办理完成",
            "batch": batch,
            "items": [self._enrich_item(item) for item in self._batch_items(batch_id)],
            "receipt": receipt,
        }

    def fail_item(self, item_id: int, reason: str | None = None) -> dict[str, Any]:
        """登记某份印件办理失败；失败件进入待复核，可由续办重试。"""
        item = store.find("award_item", item_id)
        if item is None:
            return {"ok": False, "message": f"奖项印件 {item_id} 不存在"}
        if str(item.get("status", "")) in {ITEM_DELIVERED, ITEM_ISSUED, ITEM_CORRECTED}:
            return {"ok": False, "message": "该印件已经交付或更正，不能再登记办理失败"}
        print_order = store.find("print_order", _try_int(item.get("印件工单id")))
        if print_order is not None:
            print_order["status"] = ORDER_FAILED
            print_order["需出印"] = False
            print_order["失败原因"] = reason or "印件办理失败"
        item["status"] = ITEM_FAILED
        item["备注说明"] = reason or "印件办理失败，待重试"
        batch = store.find("award_batch", _try_int(item.get("批次id")))
        if batch is not None:
            batch["回次"] = _try_int(batch.get("回次")) + 1
            item["处理回次"] = batch["回次"]
            receipt = self._make_receipt(batch, self._batch_items(batch["id"]))
            self._refresh_batch_status(batch)
        else:
            receipt = None
        return {
            "ok": True,
            "message": f"{item['队伍名称']} 的印件已登记办理失败，可续办重试",
            "item": self._enrich_item(item),
            "receipt": receipt,
        }

    # ──────────────────────────────────────────────────────
    # 更正
    # ──────────────────────────────────────────────────────
    def correct_award(
        self,
        batch_id: int,
        *,
        item_id: int | None = None,
        new_ranking_id: int | None = None,
        old_team: str | None = None,
        new_team: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """更正批次中的奖项；逐条区分“停印复用”和“既成废件”。"""
        batch = store.find("award_batch", batch_id)
        if batch is None:
            return {"ok": False, "message": f"颁奖批次 {batch_id} 不存在"}
        event_name = str(batch.get("关联赛事", ""))

        item: dict[str, Any] | None = None
        if item_id is not None:
            item = store.find("award_item", item_id)
            if item is None or _try_int(item.get("批次id")) != batch_id:
                return {"ok": False, "message": f"奖项印件 {item_id} 不属于批次 {batch_id}"}
        elif old_team:
            matches = [
                row for row in self._batch_items(batch_id)
                if row.get("当前有效") and str(row.get("队伍名称", "")) == old_team
            ]
            item = matches[0] if matches else None
        else:
            # 默认更正本届当前冠军
            champion_id = self._current_champion_item_id(event_name, batch_id=batch_id)
            item = store.find("award_item", champion_id) if champion_id else None

        if item is None:
            return {"ok": False, "message": "没有找到要更正的奖项，请提供 item_id 或旧队伍名称"}
        if not item.get("当前有效"):
            return {"ok": False, "message": "该奖项已经是更正后的旧件，不能再次更正"}
        if str(item.get("status", "")) == ITEM_ISSUED:
            return {
                "ok": False,
                "message": "该奖项已经登记颁发，不能直接更正；请先撤销颁发再办理",
            }

        ranking: dict[str, Any] | None = None
        if new_ranking_id is not None:
            ranking = store.find("ranking", new_ranking_id)
        elif new_team:
            # 同一队伍可能有多条历史排名，优先取最后一条已确认的更正排名。
            matches = [
                row for row in store.rows("ranking")
                if str(row.get("关联赛事", "")) == event_name
                and str(row.get("队伍名称", "")) == new_team
            ]
            confirmed = [row for row in matches if str(row.get("status", "")) == "已确认"]
            pool = confirmed or matches
            ranking = pool[-1] if pool else None
        if ranking is None:
            return {"ok": False, "message": "没有找到更正后的排名，请提供 new_ranking_id 或新队伍名称"}
        if str(ranking.get("关联赛事", "")) != event_name:
            return {
                "ok": False,
                "message": (
                    f"跨赛事更正被拦下：新排名属于「{ranking.get('关联赛事', '')}」，"
                    f"本批次属于「{event_name}」"
                ),
            }
        # 更正前后的排名单如果是同一条，说明没有真正的排名变更。
        if _try_int(ranking.get("id")) == _try_int(item.get("排名单id")):
            return {
                "ok": False,
                "message": (
                    f"更正前后的排名单相同（#{ranking.get('id')}），"
                    + (
                        "只调整队伍名称不能替代已确认排名；请先确认新的排名"
                        if str(ranking.get("status", "")) != "已确认"
                        else "无需重复办理"
                    )
                ),
            }
        if str(ranking.get("status", "")) != "已确认":
            return {
                "ok": False,
                "message": f"只处理本届已确认排名：新排名 #{ranking['id']} 当前为「{ranking.get('status')}」",
            }
        new_rank = _try_int(ranking.get("排名"))
        if new_rank != _try_int(item.get("名次")):
            return {
                "ok": False,
                "message": (
                    f"更正前后的名次不一致：旧件为第{item.get('名次')}名，"
                    f"新排名为第{ranking.get('排名')}名；请为对应名次更正"
                ),
            }
        if str(ranking.get("队伍名称", "")) == str(item.get("队伍名称")):
            return {"ok": False, "message": "更正前后的队伍相同，无需重复办理"}
        for other in self._batch_items(batch_id):
            if (other.get("当前有效")
                    and _try_int(other.get("排名单id")) == _try_int(ranking.get("id"))):
                return {"ok": False, "message": f"排名 #{ranking['id']} 已在本批次中，不能重复添加"}

        # 若新排名此前在别的有效批次里，先拦下，避免同一排名两张有效印件。
        for other in store.rows("award_item"):
            if (other.get("当前有效")
                    and _try_int(other.get("排名单id")) == _try_int(ranking.get("id"))
                    and _try_int(other.get("批次id")) != batch_id):
                return {
                    "ok": False,
                    "message": (
                        f"排名 #{ranking['id']} 已在批次 {other.get('批次id')} 中有效，"
                        "请先更正原批次"
                    ),
                }

        rank = _try_int(ranking.get("排名"))
        if rank == 1:
            existing_champion = self._current_champion_item_id(event_name, exclude_item_id=_try_int(item.get("id")))
            if existing_champion is not None:
                return {"ok": False, "message": "本届已有另一份当前冠军证，不能更正出两份冠军"}

        order = store.find("print_order", _try_int(item.get("印件工单id")))
        round_no = _try_int(batch.get("回次")) + 1
        batch["回次"] = round_no

        # 旧工单现场：未出纸 → 停印并可复用；已出纸 → 保留为废件待交回。
        printed = _try_int(order.get("已出印数量")) if order else 0
        if order is not None:
            if printed <= 0 and str(order.get("status", "")) in {ORDER_PENDING, ORDER_PRINTING}:
                order["status"] = ORDER_STOPPED
                order["需出印"] = False
                order["可复用"] = True
                order["停印原因"] = reason or f"冠军由{item['队伍名称']}更正为{ranking.get('队伍名称', '')}，出纸前停印"
                order["停印时间"] = _now()
                order["续接说明"] = "未出纸，工单释放给更正后的印件继续使用"
            elif printed > 0 or str(order.get("status", "")) in {ORDER_PRINTED, ORDER_DELIVERED}:
                if str(order.get("status", "")) != ORDER_RETURNED:
                    order["status"] = ORDER_PRINTED
                order["需出印"] = False
                order["可复用"] = False
                order["停印原因"] = reason or f"{item['队伍名称']} 的印件已被更正，停止继续使用"
                order["废件数量"] = printed or _try_int(order.get("印制数量"))
                order["废件交回状态"] = "待交回"
                order["废件交回指引"] = "已出印的旧证书整批交回印房登记，不得进入颁发窗口"

        # 旧印件作废，保留现场；旧证书撤出当前待发放。
        item["当前有效"] = False
        item["status"] = ITEM_CORRECTED
        item["更正时间"] = _now()
        item["更正说明"] = reason or f"更正为 {ranking.get('队伍名称', '')}（排名 #{ranking['id']}）"
        old_cert = store.find("certificate", _try_int(item.get("关联证书id")))
        if old_cert is not None:
            old_cert["当前有效"] = False
            old_cert["作废原因"] = item["更正说明"]
            old_cert["备注说明"] = (
                f"{old_cert.get('备注说明', '')} | 已更正作废：{item['更正说明']}"
            ).strip(" |")

        # 新印件：沿用旧工单的复用记录，从新工单继续办理。
        new_item = {
            "id": _next_id("award_item"),
            "批次id": batch_id,
            "关联赛事": event_name,
            "奖项名称": _rank_label(rank),
            "证书类型": _certificate_type(rank),
            "排名单id": _try_int(ranking.get("id")),
            "队伍名称": str(ranking.get("队伍名称", "")),
            "名次": str(ranking.get("排名", "")),
            "总积分": str(ranking.get("总积分", "")),
            "排名快照": _ranking_snapshot(ranking),
            "status": ITEM_PENDING,
            "当前有效": True,
            "处理回次": round_no,
            "交付回次": None,
            "印件工单id": None,
            "关联证书id": None,
            "更正自": _try_int(item.get("id")),
            "更正去向": None,
            "备注说明": f"由 {item['队伍名称']} 更正而来",
        }
        store.rows("award_item").append(new_item)
        item["更正去向"] = new_item["id"]

        new_order = self._create_order(new_item, batch, round_no=round_no)
        new_item["印件工单id"] = new_order["id"]
        if order is not None:
            new_order["续接自"] = _try_int(order.get("id"))
            if str(order.get("status", "")) == ORDER_STOPPED and order.get("可复用"):
                new_order["复用自"] = _try_int(order.get("id"))
                new_order["复用说明"] = (
                    f"承接工单 {order['id']} 的未出印额度，旧工单不再为"
                    f"{item['队伍名称']} 出纸"
                )
                order["复用去向"] = new_order["id"]

        receipt = self._make_receipt(batch, self._batch_items(batch_id))
        self._refresh_batch_status(batch)
        old_printed = bool(order and _try_int(order.get("废件数量")))
        return {
            "ok": True,
            "message": (
                f"已把 {item['队伍名称']} 更正为 {new_item['队伍名称']}；"
                + (
                    f"旧工单 {order['id']} 已出纸 {order.get('废件数量')} 份，登记为待交回废件，"
                    f"新印件从工单 {new_order['id']} 继续"
                    if old_printed else
                    f"旧工单 {order['id']} 尚未出纸，已停印并复用给新工单 {new_order['id']}"
                )
            ),
            "old_item": self._enrich_item(item),
            "new_item": self._enrich_item(new_item),
            "old_order": self._enrich_order(order) if order else None,
            "new_order": self._enrich_order(new_order),
            "waste_to_return": bool(old_printed),
            "receipt": receipt,
            "batch": batch,
        }

    # ──────────────────────────────────────────────────────
    # 登记颁发
    # ──────────────────────────────────────────────────────
    def issue_item(self, item_id: int, receipt_id: int | None = None) -> dict[str, Any]:
        """登记颁发：必须关联到把该印件列为“已交付”的颁奖处理回执。"""
        item = store.find("award_item", item_id)
        if item is None:
            return {"ok": False, "message": f"奖项印件 {item_id} 不存在"}
        if not item.get("当前有效"):
            return {"ok": False, "message": "该印件已被更正作废，不能在颁发窗口领件"}
        if str(item.get("status", "")) == ITEM_ISSUED:
            return {"ok": False, "message": "该奖项已经登记颁发，不能重复领件"}
        if str(item.get("status", "")) != ITEM_DELIVERED:
            return {
                "ok": False,
                "message": f"该印件当前为「{item.get('status')}」，还不能登记颁发",
            }

        batch_id = _try_int(item.get("批次id"))
        receipt: dict[str, Any] | None = None
        if receipt_id is not None:
            receipt = store.find("award_receipt", receipt_id)
            if receipt is None or _try_int(receipt.get("批次id")) != batch_id:
                return {
                    "ok": False,
                    "message": f"回执 {receipt_id} 与奖项所属批次 {batch_id} 无关联，不能登记颁发",
                }
            row = next(
                (entry for entry in receipt.get("items", [])
                 if _try_int(entry.get("奖项id")) == item_id),
                None,
            )
            if row is None or row.get("状态") != RECEIPT_DELIVERED:
                return {
                    "ok": False,
                    "message": f"回执 {receipt_id} 未把该奖项列为已交付，不能登记颁发",
                }
        else:
            receipt = self._delivery_receipt_for_item(item_id)
            if receipt is None:
                return {
                    "ok": False,
                    "message": "找不到把该奖项列为已交付的颁奖处理回执，不能登记颁发",
                }

        rank = _try_int(item.get("名次"))
        if rank == 1 or str(item.get("证书类型", "")) == "冠军证书":
            other_issued = [
                row for row in store.rows("award_item")
                if (row.get("当前有效")
                    and str(row.get("关联赛事", "")) == str(item.get("关联赛事", ""))
                    and _try_int(row.get("名次")) == 1
                    and str(row.get("status", "")) == ITEM_ISSUED
                    and _try_int(row.get("id")) != item_id)
            ]
            if other_issued:
                return {
                    "ok": False,
                    "message": (
                        f"本届冠军证已由奖项 {other_issued[0]['id']}（{other_issued[0].get('队伍名称')}）"
                        "领件，禁止两名冠军同时领件"
                    ),
                }
            other_current = [
                row for row in store.rows("award_item")
                if (row.get("当前有效")
                    and str(row.get("关联赛事", "")) == str(item.get("关联赛事", ""))
                    and _try_int(row.get("名次")) == 1
                    and _try_int(row.get("id")) != item_id)
            ]
            if other_current:
                # 更正后的旧件应当已 current=False；还出现另一份说明数据有冲突。
                valid_other = [
                    row for row in other_current
                    if str(row.get("status", "")) in ACTIVE_ITEM_STATUSES
                ]
                if valid_other:
                    return {
                        "ok": False,
                        "message": (
                            f"本届还有另一份有效冠军印件（奖项 {valid_other[0]['id']}），"
                            "颁发窗口只能把一份看作当前冠军证"
                        ),
                    }

        item["status"] = ITEM_ISSUED
        item["颁发回执id"] = _try_int(receipt.get("id"))
        item["颁发回次"] = _try_int(receipt.get("回次"))
        item["颁发时间"] = _now()

        certificate = store.find("certificate", _try_int(item.get("关联证书id")))
        if certificate is not None:
            certificate["status"] = "已颁发"
            certificate["pending"] = False
            certificate["颁发状态"] = "已颁发"
            certificate["发放记录"] = (
                f"{_now()} 由颁奖处理回执 #{receipt.get('id')}（第{receipt.get('回次')}回次）登记颁发"
            )
            certificate["颁发回执"] = _try_int(receipt.get("id"))
            certificate["当前有效"] = True

        issue = {
            "id": _next_id("award_issue"),
            "奖项id": item_id,
            "证书id": item.get("关联证书id"),
            "回执id": receipt.get("id"),
            "回次": receipt.get("回次"),
            "关联赛事": item.get("关联赛事"),
            "队伍名称": item.get("队伍名称"),
            "证书类型": item.get("证书类型"),
            "颁发时间": item["颁发时间"],
        }
        store.rows("award_issue").append(issue)
        self._refresh_batch_status(store.find("award_batch", batch_id) or {})
        return {
            "ok": True,
            "message": (
                f"{item['队伍名称']} 的{item.get('证书类型')}已登记颁发"
                f"（回执 #{receipt.get('id')} / 第{receipt.get('回次')}回次）"
            ),
            "item": self._enrich_item(item),
            "certificate": certificate,
            "receipt": receipt,
            "issue": issue,
        }

    def issue_by_certificate(self, certificate_id: int) -> dict[str, Any]:
        certificate = store.find("certificate", certificate_id)
        if certificate is None:
            return {"ok": False, "message": f"证书单 {certificate_id} 不存在"}
        item_id = certificate.get("颁奖奖项id")
        if item_id in (None, ""):
            return {"ok": False, "message": "证书单没有关联颁奖办理记录"}
        return self.issue_item(_try_int(item_id))

    # ──────────────────────────────────────────────────────
    # 印房工单动作
    # ──────────────────────────────────────────────────────
    def stop_order(self, order_id: int, reason: str | None = None) -> dict[str, Any]:
        order = store.find("print_order", order_id)
        if order is None:
            return {"ok": False, "message": f"开印工单 {order_id} 不存在"}
        printed = _try_int(order.get("已出印数量"))
        status = str(order.get("status", ""))
        if status == ORDER_STOPPED:
            return {"ok": True, "message": "工单已停印", "order": self._enrich_order(order)}
        if printed > 0 or status in {ORDER_PRINTED, ORDER_DELIVERED, ORDER_RETURNED}:
            return {
                "ok": False,
                "message": "该工单已经出纸，不能停印；请按废件交回流程处理旧印件",
                "order": self._enrich_order(order),
            }
        if status in {ORDER_FAILED}:
            return {"ok": False, "message": "该工单已办理失败，请走续办重试"}
        order["status"] = ORDER_STOPPED
        order["需出印"] = False
        order["可复用"] = True
        order["停印原因"] = reason or "赛事经理通知停印"
        order["停印时间"] = _now()
        item = store.find("award_item", _try_int(order.get("奖项id")))
        if item is not None and item.get("当前有效") and str(item.get("status", "")) == ITEM_PENDING:
            item["status"] = ITEM_REVIEW
            item["备注说明"] = "开印工单已停印，等待赛事经理确认是更正还是恢复"
        return {
            "ok": True,
            "message": "工单已停印，尚未出纸，可复用给下一项",
            "order": self._enrich_order(order),
        }

    def complete_order(self, order_id: int) -> dict[str, Any]:
        order = store.find("print_order", order_id)
        if order is None:
            return {"ok": False, "message": f"开印工单 {order_id} 不存在"}
        status = str(order.get("status", ""))
        if status in {ORDER_STOPPED, ORDER_FAILED, ORDER_RETURNED}:
            return {
                "ok": False,
                "message": (
                    f"停印和完成原工单发生冲突：工单 {order_id} 已为「{status}」，"
                    "不能再按原工单完成出印"
                ),
                "order": self._enrich_order(order),
            }
        if status in {ORDER_PRINTED, ORDER_DELIVERED}:
            return {
                "ok": True,
                "message": "工单此前已经出印，无需重复完成",
                "order": self._enrich_order(order),
            }
        order["status"] = ORDER_PRINTED
        order["已出印数量"] = _try_int(order.get("印制数量"))
        order["出印时间"] = _now()
        return {
            "ok": True,
            "message": f"工单 {order_id} 已完成出印，等待颁奖办理交付",
            "order": self._enrich_order(order),
        }

    def retarget_order(self, order_id: int, item_id: int) -> dict[str, Any]:
        """把停印后未出纸的工单复用给下一项印件。"""
        order = store.find("print_order", order_id)
        if order is None:
            return {"ok": False, "message": f"开印工单 {order_id} 不存在"}
        if str(order.get("status", "")) != ORDER_STOPPED:
            return {"ok": False, "message": "只有停印且未出纸的工单可以复用"}
        if not order.get("可复用"):
            return {"ok": False, "message": "该工单已经复用或不可复用"}
        target = store.find("award_item", item_id)
        if target is None or not target.get("当前有效"):
            return {"ok": False, "message": f"目标印件 {item_id} 不存在或已作废"}
        if str(target.get("status", "")) in {ITEM_DELIVERED, ITEM_ISSUED, ITEM_CORRECTED}:
            return {"ok": False, "message": "目标印件已交付或作废，不能承接该工单"}
        old_item = store.find("award_item", _try_int(order.get("奖项id")))
        new_order = self._replacement_order(
            target, store.find("award_batch", _try_int(target.get("批次id"))) or {},
            order, _try_int(target.get("处理回次")) or 1,
        )
        target["印件工单id"] = new_order["id"]
        order["复用去向"] = new_order["id"]
        return {
            "ok": True,
            "message": (
                f"工单 {order_id} 未出纸，已复用给 {target.get('队伍名称')}，"
                f"新工单 {new_order['id']} 继续办理"
            ),
            "order": self._enrich_order(order),
            "new_order": self._enrich_order(new_order),
            "old_item": self._enrich_item(old_item) if old_item else None,
            "target_item": self._enrich_item(target),
        }

    def return_waste(self, order_id: int) -> dict[str, Any]:
        order = store.find("print_order", order_id)
        if order is None:
            return {"ok": False, "message": f"开印工单 {order_id} 不存在"}
        if _try_int(order.get("废件数量")) <= 0:
            return {"ok": False, "message": "该工单没有已印废件需要交回"}
        if str(order.get("废件交回状态", "")) == "已交回":
            return {"ok": True, "message": "废件此前已经交回", "order": self._enrich_order(order)}
        order["废件交回状态"] = "已交回"
        order["废件交回时间"] = _now()
        if str(order.get("status", "")) == ORDER_PRINTED:
            order["status"] = ORDER_RETURNED
        return {
            "ok": True,
            "message": f"已登记交回 {order.get('废件数量')} 份旧印件，旧件不得进入颁发窗口",
            "order": self._enrich_order(order),
        }

    # ──────────────────────────────────────────────────────
    # 内部：印件、工单、回执
    # ──────────────────────────────────────────────────────
    def _create_order(
        self,
        item: dict[str, Any],
        batch: dict[str, Any],
        *,
        round_no: int,
    ) -> dict[str, Any]:
        order = {
            "id": _next_id("print_order"),
            "批次id": _try_int(batch.get("id")),
            "奖项id": _try_int(item.get("id")),
            "关联赛事": item.get("关联赛事"),
            "队伍名称": item.get("队伍名称"),
            "排名单id": _try_int(item.get("排名单id")),
            "名次": str(item.get("名次", "")),
            "证书类型": item.get("证书类型"),
            "排名快照": item.get("排名快照"),
            "印制数量": 1,
            "status": ORDER_PENDING,
            "需出印": True,
            "已出印数量": 0,
            "回次": round_no,
            "续接自": None,
            "复用自": None,
            "复用去向": None,
            "可复用": False,
            "停印原因": "",
            "废件数量": 0,
            "废件交回状态": "",
            "创建时间": _now(),
        }
        store.rows("print_order").append(order)
        return order

    def _replacement_order(
        self,
        item: dict[str, Any],
        batch: dict[str, Any],
        old_order: dict[str, Any] | None,
        round_no: int,
    ) -> dict[str, Any]:
        new_order = self._create_order(item, batch, round_no=round_no)
        if old_order is not None:
            old_id = _try_int(old_order.get("id"))
            new_order["续接自"] = old_id
            if old_order.get("可复用") and not old_order.get("复用去向"):
                new_order["复用自"] = old_id
                new_order["复用说明"] = f"承接工单 {old_id} 的未出印额度"
                old_order["复用去向"] = new_order["id"]
                old_order["可复用"] = False
        return new_order

    def _deliver_item(
        self,
        item: dict[str, Any],
        order: dict[str, Any],
        batch: dict[str, Any],
        round_no: int,
    ) -> None:
        item["status"] = ITEM_DELIVERED
        item["交付回次"] = round_no
        item["处理回次"] = round_no
        item["交付时间"] = _now()
        order["status"] = ORDER_DELIVERED
        order["需出印"] = False
        order["交付时间"] = _now()
        order["回次"] = round_no

        certificate = store.find("certificate", _try_int(item.get("关联证书id")))
        if certificate is None:
            certificate = {
                "id": _next_id("certificate"),
                "status": "已制作",
                "pending": False,
                "abnormal": False,
                "获奖队伍": item.get("队伍名称"),
                "证书类型": item.get("证书类型"),
                "颁发日期": str((_event_by_name(str(item.get("关联赛事", ""))) or {}).get("结束日期", "")),
                "印制数量": _try_int(order.get("印制数量")),
                "颁发状态": "已制作",
                "设计稿": f"{item.get('证书类型')}-{item.get('关联赛事')}.pdf",
                "发放记录": "",
                "备注说明": (
                    f"{item.get('关联赛事')} {item.get('奖项名称')}，"
                    f"第{round_no}回次出印交付"
                ),
            }
            store.rows("certificate").append(certificate)
            item["关联证书id"] = certificate["id"]
        certificate.update({
            "关联赛事": item.get("关联赛事"),
            "关联排名单": item.get("排名单id"),
            "排名快照": item.get("排名快照"),
            "处理回次": round_no,
            "颁奖批次id": _try_int(batch.get("id")),
            "颁奖奖项id": _try_int(item.get("id")),
            "印件工单id": _try_int(order.get("id")),
            "当前有效": True,
        })

    def _make_receipt(
        self,
        batch: dict[str, Any],
        items: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """按当前现场生成回执；旧回条已落库，不会被后续续办改写。"""
        round_no = _try_int(batch.get("回次")) or 1
        rows: list[dict[str, Any]] = []
        counts = {RECEIPT_DELIVERED: 0, RECEIPT_REVIEW: 0, RECEIPT_UNPROCESSED: 0}
        for item in items:
            category = self._receipt_category(item)
            counts[category] += 1
            order = store.find("print_order", _try_int(item.get("印件工单id")))
            rows.append({
                "奖项id": _try_int(item.get("id")),
                "奖项名称": item.get("奖项名称"),
                "队伍名称": item.get("队伍名称"),
                "名次": item.get("名次"),
                "证书类型": item.get("证书类型"),
                "排名快照": item.get("排名快照"),
                "当前有效": bool(item.get("当前有效")),
                "状态": category,
                "印件状态": item.get("status"),
                "变更类型": self._change_type(item),
                "处理回次": _try_int(item.get("处理回次")),
                "交付回次": item.get("交付回次"),
                "印件工单id": item.get("印件工单id"),
                "工单状态": order.get("status") if order else None,
                "可登记颁发": bool(
                    item.get("当前有效")
                    and str(item.get("status", "")) == ITEM_DELIVERED
                ),
            })
        receipt = {
            "id": _next_id("award_receipt"),
            "批次id": _try_int(batch.get("id")),
            "关联赛事": batch.get("关联赛事"),
            "回次": round_no,
            "生成时间": _now(),
            "已交付": counts[RECEIPT_DELIVERED],
            "待复核": counts[RECEIPT_REVIEW],
            "未办理": counts[RECEIPT_UNPROCESSED],
            "items": rows,
        }
        store.rows("award_receipt").append(receipt)
        # 把交付回执写回证书，便于“已印证书核对当时排名和处理回次”。
        for row in rows:
            if row["状态"] != RECEIPT_DELIVERED:
                continue
            item = store.find("award_item", row["奖项id"])
            certificate = store.find("certificate", _try_int((item or {}).get("关联证书id")))
            if certificate is not None:
                if not certificate.get("颁奖回执"):
                    certificate["颁奖回执"] = receipt["id"]
                # 处理回次以首次交付回次为准，后续回次不改写印制时的现场。
                if not certificate.get("处理回次"):
                    certificate["处理回次"] = row.get("交付回次") or receipt["回次"]
        return receipt

    def _receipt_category(self, item: dict[str, Any]) -> str:
        status = str(item.get("status", ""))
        if status in {ITEM_DELIVERED, ITEM_ISSUED} and item.get("当前有效"):
            return RECEIPT_DELIVERED
        if status == ITEM_PENDING:
            return RECEIPT_UNPROCESSED
        return RECEIPT_REVIEW

    def _change_type(self, item: dict[str, Any]) -> str:
        if not item.get("当前有效") and str(item.get("status", "")) == ITEM_CORRECTED:
            return "更正"
        if item.get("更正自"):
            return "更正新增"
        order = store.find("print_order", _try_int(item.get("印件工单id")))
        if (str(item.get("status", "")) in {ITEM_DELIVERED, ITEM_ISSUED}
                or (order is not None and _try_int(order.get("已出印数量")) > 0)):
            return "既成印件"
        return "待办理"

    def _delivery_receipt_for_item(self, item_id: int) -> dict[str, Any] | None:
        item = store.find("award_item", item_id)
        if item is None:
            return None
        issued_round = item.get("颁发回次")
        delivery_round = item.get("交付回次")
        matches: list[dict[str, Any]] = []
        for row in store.rows("award_receipt"):
            if _try_int(row.get("批次id")) != _try_int(item.get("批次id")):
                continue
            for entry in row.get("items", []):
                if _try_int(entry.get("奖项id")) != item_id:
                    continue
                if entry.get("状态") != RECEIPT_DELIVERED:
                    continue
                if (issued_round is not None
                        and _try_int(entry.get("处理回次")) != _try_int(issued_round)):
                    continue
                matches.append(row)
                break
        return matches[-1] if matches else None

    def _latest_receipt(self, batch_id: int) -> dict[str, Any] | None:
        receipts = [
            row for row in store.rows("award_receipt")
            if _try_int(row.get("批次id")) == batch_id
        ]
        receipts.sort(key=lambda row: _try_int(row.get("回次")))
        return self._enrich_receipt(receipts[-1]) if receipts else None

    def _enrich_receipt(self, receipt: dict[str, Any]) -> dict[str, Any]:
        """给回执逐条补上“现在还能不能登记颁发”，不回写已落库的回条内容。"""
        enriched = dict(receipt)
        item_ids = {_try_int(row.get("奖项id")) for row in receipt.get("items", [])}
        pending = self.pending_issues(str(receipt.get("关联赛事", "")) or None)
        issuable_ids = {
            _try_int(row.get("id")) for row in pending["items"] if row.get("可登记颁发")
        }
        enriched["items"] = [
            {
                **row,
                "仍可登记颁发": _try_int(row.get("奖项id")) in issuable_ids,
            }
            for row in receipt.get("items", [])
            if _try_int(row.get("奖项id")) in item_ids
        ]
        enriched["可继续核对"] = [
            row for row in enriched["items"] if row.get("仍可登记颁发")
        ]
        return enriched

    def _refresh_batch_status(self, batch: dict[str, Any]) -> None:
        if not batch:
            return
        items = self._batch_items(_try_int(batch.get("id")))
        current = [item for item in items if item.get("当前有效")]
        if not current:
            batch["status"] = BATCH_CORRECTED
            return
        delivered = sum(
            1 for item in current
            if str(item.get("status", "")) in {ITEM_DELIVERED, ITEM_ISSUED}
        )
        if delivered == len(current):
            batch["status"] = BATCH_DONE
        elif delivered > 0:
            batch["status"] = BATCH_PARTIAL
        elif all(str(item.get("status", "")) == ITEM_CORRECTED for item in items):
            batch["status"] = BATCH_CORRECTED
        else:
            batch["status"] = BATCH_PROCESSING

    def _current_champion_item_id(
        self,
        event: str | None,
        *,
        batch_id: int | None = None,
        exclude_item_id: int | None = None,
    ) -> int | None:
        candidates = []
        for row in store.rows("award_item"):
            if not row.get("当前有效"):
                continue
            if _try_int(row.get("名次")) != 1:
                continue
            if event and str(row.get("关联赛事", "")) != event:
                continue
            if batch_id is not None and _try_int(row.get("批次id")) != batch_id:
                continue
            if exclude_item_id is not None and _try_int(row.get("id")) == exclude_item_id:
                continue
            if str(row.get("status", "")) in CLOSED_ITEM_STATUSES:
                continue
            candidates.append(row)
        if not candidates:
            return None
        # 已经登记颁发的冠军优先视为当前冠军；否则取最近更正出来的那件。
        issued = [row for row in candidates if str(row.get("status", "")) == ITEM_ISSUED]
        pool = issued or candidates
        pool.sort(key=lambda row: _try_int(row.get("id")))
        return _try_int(pool[-1].get("id"))

    def _batch_items(self, batch_id: int) -> list[dict[str, Any]]:
        """批次下的原始印件行（内部写操作用）。对外返回前用 _enrich_item 补齐视图字段。"""
        return [
            row for row in store.rows("award_item")
            if _try_int(row.get("批次id")) == batch_id
        ]

    def _enrich_item(self, item: dict[str, Any]) -> dict[str, Any]:
        enriched = dict(item)
        order = store.find("print_order", _try_int(item.get("印件工单id")))
        enriched["印件工单"] = self._enrich_order(order) if order else None
        enriched["变更类型"] = self._change_type(item)
        is_champion = _try_int(item.get("名次")) == 1
        current_champion_id = (
            self._current_champion_item_id(str(item.get("关联赛事", "")))
            if is_champion else None
        )
        enriched["当前冠军证"] = bool(
            is_champion and _try_int(item.get("id")) == current_champion_id
        )
        enriched["可登记颁发"] = bool(
            item.get("当前有效")
            and str(item.get("status", "")) == ITEM_DELIVERED
            and (not is_champion or enriched["当前冠军证"])
            and self._delivery_receipt_for_item(_try_int(item.get("id"))) is not None
        )
        return enriched

    def _enrich_order(self, order: dict[str, Any]) -> dict[str, Any]:
        enriched = dict(order)
        item = store.find("award_item", _try_int(order.get("奖项id")))
        status = str(order.get("status", ""))
        needs_printing = bool(
            order.get("需出印")
            and status in {ORDER_PENDING, ORDER_PRINTING}
            and item is not None
            and item.get("当前有效")
        )
        waste_count = _try_int(order.get("废件数量"))
        enriched.update({
            "是否还需出印": needs_printing,
            "可复用": bool(order.get("可复用")) and not order.get("复用去向"),
            "复用去向": order.get("复用去向"),
            "续接工单": order.get("续接自"),
            "复用自工单": order.get("复用自"),
            "当前奖项id": order.get("奖项id"),
            "当前队伍名称": item.get("队伍名称") if item else order.get("队伍名称"),
            "废件": {
                "数量": waste_count,
                "交回状态": order.get("废件交回状态") or ("无需交回" if waste_count == 0 else "待交回"),
                "交回时间": order.get("废件交回时间"),
                "交回指引": (
                    "已出印的作废证书整批交回印房登记，不得进入颁发窗口"
                    if waste_count > 0 else ""
                ),
            },
            "停印说明": order.get("停印原因", ""),
        })
        return enriched

    def _reopen_checklist(self, items: list[dict[str, Any]]) -> dict[str, Any]:
        """重开批次时的逐条核对：区分更正现场、既成印件和待办理。

        三类按印件当前现场互斥归类；“可登记颁发”是叠加在它们之上的办理提示。
        """
        corrections: list[dict[str, Any]] = []
        printed: list[dict[str, Any]] = []
        pending: list[dict[str, Any]] = []
        issuable: list[dict[str, Any]] = []
        for row in items:
            enriched = self._enrich_item(row)
            change = enriched["变更类型"]
            if change == "更正":
                # 已被更正掉的旧件：只保留现场，不再继续办理。
                corrections.append(enriched)
            elif change == "既成印件":
                printed.append(enriched)
            else:
                # 待办理、办理失败、待复核，以及更正后新生成、还需要继续出印的印件。
                pending.append(enriched)
            if enriched["可登记颁发"]:
                issuable.append(enriched)
        return {
            "更正": corrections,
            "既成印件": printed,
            "待办理": pending,
            "可登记颁发": issuable,
        }

    def _batch_summary(
        self,
        batch: dict[str, Any],
        *,
        items: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        items = items if items is not None else self._batch_items(_try_int(batch.get("id")))
        current = [item for item in items if item.get("当前有效")]
        return {
            "id": _try_int(batch.get("id")),
            "关联赛事": batch.get("关联赛事"),
            "status": batch.get("status"),
            "回次": batch.get("回次"),
            "提交时间": batch.get("提交时间"),
            "奖项数": len(items),
            "当前有效奖项数": len(current),
            "已交付": sum(
                1 for item in current
                if str(item.get("status", "")) in {ITEM_DELIVERED, ITEM_ISSUED}
            ),
            "待复核": sum(
                1 for item in current
                if str(item.get("status", "")) in {ITEM_REVIEW, ITEM_FAILED}
            ),
            "未办理": sum(1 for item in current if str(item.get("status", "")) == ITEM_PENDING),
        }


award_service = AwardService()
