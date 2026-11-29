"""赛事收尾批量颁奖测试：批次、印房、更正、回执与颁发窗口。"""
from __future__ import annotations

import pytest

from app.seed_award import SUMMER_EVENT, WINTER_EVENT
from app.services.award import award_service
from app.store import store

SUMMER_RANKINGS = [101, 102, 103]


@pytest.fixture(autouse=True)
def clean_award_tables():
    """每个用例前把颁奖运行表清空，排名/赛事保持示例数据。"""
    for module in ("award_batch", "award_item", "award_receipt", "award_issue", "print_order"):
        store.rows(module).clear()
    yield


def submit_summer(ranking_ids: list[int] | None = None) -> dict:
    result = award_service.submit_batch(
        event=SUMMER_EVENT, ranking_ids=ranking_ids or SUMMER_RANKINGS,
    )
    assert result["ok"], result["message"]
    return result


def orders_by_team(batch: dict) -> dict[str, int]:
    return {item["队伍名称"]: item["印件工单id"] for item in batch["items"]}


class TestBatchSubmit:
    def test_selects_confirmed_rankings_of_one_event(self):
        result = submit_summer()
        assert result["ok"]
        assert {item["队伍名称"] for item in result["items"]} == {"甲队", "丙队", "丁队"}
        # 待确认的戊队不应进入批次
        assert "戊队" not in {item["队伍名称"] for item in result["items"]}

    def test_rejects_cross_event_rankings(self):
        result = award_service.submit_batch(
            event=SUMMER_EVENT, ranking_ids=[101, 105],
        )
        assert not result["ok"]
        assert "跨赛事提交制证被拦下" in result["message"]
        assert store.rows("award_batch") == []

    def test_rejects_unconfirmed_ranking(self):
        result = award_service.submit_batch(
            event=SUMMER_EVENT, ranking_ids=[101, 104],
        )
        assert not result["ok"]
        assert "已确认排名" in result["message"]
        assert store.rows("award_batch") == []

    def test_rejects_pending_ranking_even_when_event_matches(self):
        result = award_service.submit_batch(event=SUMMER_EVENT, ranking_ids=[104])
        assert not result["ok"]
        assert "尚未确认" in result["message"]

    def test_event_only_submits_confirmed_rankings(self):
        result = award_service.submit_batch(event=SUMMER_EVENT)
        assert result["ok"]
        # 冠军有两个历史已确认排名（101 与迟到的更正排名 106），按名次取最新一条。
        assert {item["排名单id"] for item in result["items"]} == {106, 102, 103}

    def test_same_ranking_cannot_be_submitted_twice(self):
        submit_summer()
        second = award_service.submit_batch(event=SUMMER_EVENT, ranking_ids=[102])
        assert not second["ok"]
        assert "已在批次" in second["message"]

    def test_receipt_starts_with_all_unprocessed(self):
        receipt = submit_summer()["receipt"]
        assert receipt["未办理"] == 3
        assert receipt["已交付"] == 0
        assert receipt["待复核"] == 0


class TestChampionCorrectionBeforePrinting:
    def test_stop_then_complete_conflicts(self):
        batch = submit_summer()
        order_id = orders_by_team(batch)["甲队"]
        stopped = award_service.stop_order(order_id, "冠军有申诉待更正")
        assert stopped["ok"]
        completed = award_service.complete_order(order_id)
        assert not completed["ok"]
        assert "停印和完成原工单发生冲突" in completed["message"]

    def test_correction_reuses_unprinted_order(self):
        batch = submit_summer()
        order_id = orders_by_team(batch)["甲队"]
        award_service.stop_order(order_id, "出纸前更正冠军")

        result = award_service.correct_award(batch["batch"]["id"], new_team="乙队")
        assert result["ok"], result["message"]
        assert result["waste_to_return"] is False

        old_order = award_service.get_order(order_id)["order"]
        assert old_order["是否还需出印"] is False
        assert old_order["复用去向"] == result["new_order"]["id"]
        assert old_order["废件"]["数量"] == 0

        new_order = result["new_order"]
        assert new_order["是否还需出印"] is True
        assert new_order["复用自工单"] == order_id
        assert result["new_item"]["排名单id"] == 106

    def test_correction_must_keep_same_rank(self):
        batch = submit_summer()
        # 把冠军更正成亚军排名会被拦下，避免错位改到别的名次
        result = award_service.correct_award(batch["batch"]["id"], new_ranking_id=102)
        assert not result["ok"]
        assert "名次不一致" in result["message"]

    def test_correction_rejects_unconfirmed_new_ranking(self):
        batch = submit_summer()
        result = award_service.correct_award(batch["batch"]["id"], new_ranking_id=104)
        assert not result["ok"]
        assert "只处理本届已确认排名" in result["message"]

    def test_correction_rejects_cross_event_ranking(self):
        batch = submit_summer()
        result = award_service.correct_award(batch["batch"]["id"], new_ranking_id=105)
        assert not result["ok"]
        assert "跨赛事更正被拦下" in result["message"]

    def test_reopen_lists_correction_and_pending(self):
        batch = submit_summer()
        award_service.correct_award(batch["batch"]["id"], new_team="乙队")
        detail = award_service.get_batch(batch["batch"]["id"])
        checklist = detail["重开核对"]
        # 更正组的旧件保留现场；更正新增的乙队还需要继续出印，归入待办理。
        assert {item["队伍名称"] for item in checklist["更正"]} == {"甲队"}
        assert {item["队伍名称"] for item in checklist["待办理"]} == {"乙队", "丙队", "丁队"}
        # 三类互斥：同一条印件只出现一次
        all_names = [
            (item["队伍名称"], item["id"])
            for group in ("更正", "既成印件", "待办理")
            for item in checklist[group]
        ]
        assert len(all_names) == len(set(all_names))

    def test_reopen_separates_existing_prints(self):
        batch = submit_summer()
        bid = batch["batch"]["id"]
        award_service.process_batch(bid)
        award_service.correct_award(bid, new_team="乙队")
        checklist = award_service.get_batch(bid)["重开核对"]
        assert {item["队伍名称"] for item in checklist["既成印件"]} == {"丙队", "丁队"}
        assert {item["队伍名称"] for item in checklist["更正"]} == {"甲队"}
        assert [item["队伍名称"] for item in checklist["待办理"]] == ["乙队"]

    def test_continue_prints_only_new_champion_order(self):
        batch = submit_summer()
        old_order = orders_by_team(batch)["甲队"]
        award_service.stop_order(old_order)
        award_service.correct_award(batch["batch"]["id"], new_team="乙队")

        result = award_service.process_batch(batch["batch"]["id"])
        assert result["ok"]
        old_state = award_service.get_order(old_order)["order"]
        assert old_state["status"] == "已停印"
        assert old_state["已出印数量"] == 0
        champion = next(
            item for item in result["items"]
            if item["队伍名称"] == "乙队"
        )
        assert champion["status"] == "已交付"
        assert champion["印件工单"]["复用自工单"] == old_order


class TestChampionCorrectionAfterPrinting:
    def test_printed_old_certificate_becomes_waste(self):
        batch = submit_summer()
        order_id = orders_by_team(batch)["甲队"]
        award_service.complete_order(order_id)

        result = award_service.correct_award(batch["batch"]["id"], new_team="乙队")
        assert result["ok"]
        assert result["waste_to_return"] is True

        old_order = award_service.get_order(order_id)["order"]
        assert old_order["是否还需出印"] is False
        assert old_order["废件"]["数量"] == 1
        assert old_order["废件"]["交回状态"] == "待交回"

        returned = award_service.return_waste(order_id)
        assert returned["ok"]
        assert award_service.get_order(order_id)["order"]["废件"]["交回状态"] == "已交回"

    def test_old_and_new_are_never_both_issuable(self):
        batch = submit_summer()
        award_service.complete_order(orders_by_team(batch)["甲队"])
        award_service.process_batch(batch["batch"]["id"])

        before = award_service.pending_issues(SUMMER_EVENT)
        champions_before = [item for item in before["items"] if item["当前冠军证"]]
        assert [item["队伍名称"] for item in champions_before] == ["甲队"]

        award_service.correct_award(batch["batch"]["id"], new_team="乙队")
        award_service.process_batch(batch["batch"]["id"])

        after = award_service.pending_issues(SUMMER_EVENT)
        champion_items = [item for item in after["items"] if item["名次"] == "1"]
        assert {item["队伍名称"] for item in champion_items} == {"乙队"}
        assert [item["队伍名称"] for item in champion_items if item["当前冠军证"]] == ["乙队"]

        old_item = award_service.get_item(1)["item"]
        assert old_item["当前有效"] is False
        assert old_item["status"] == "已更正"
        assert old_item["可登记颁发"] is False


class TestReceipts:
    def test_old_receipt_is_not_rewritten(self):
        batch = submit_summer()
        bid = batch["batch"]["id"]
        first_round = batch["receipt"]
        assert first_round["回次"] == 1

        award_service.process_batch(bid)
        receipts = award_service.list_receipts(bid)["items"]
        original = next(row for row in receipts if row["回次"] == 1)
        assert original["未办理"] == 3
        assert original["已交付"] == 0

    def test_receipt_splits_delivered_review_unprocessed(self):
        batch = submit_summer()
        bid = batch["batch"]["id"]
        orders = orders_by_team(batch)
        award_service.fail_item(2, "纸张卡住")

        # 甲队直接交付、丙队失败待复核、丁队继续办理
        award_service.complete_order(orders["甲队"])
        result = award_service.process_batch(bid, item_ids=[1])
        assert result["receipt"]["已交付"] == 1
        assert result["receipt"]["待复核"] >= 1
        assert result["receipt"]["未办理"] >= 1

    def test_failed_item_can_be_retried(self):
        batch = submit_summer()
        bid = batch["batch"]["id"]
        original_order = orders_by_team(batch)["丙队"]
        failure = award_service.fail_item(2, "打印偏色")
        assert failure["ok"]
        assert failure["item"]["status"] == "办理失败"

        retried = award_service.process_batch(bid, item_ids=[2])
        item = next(row for row in retried["items"] if row["id"] == 2)
        assert item["status"] == "已交付"
        new_order = item["印件工单"]
        assert new_order["id"] != original_order
        assert new_order["续接自"] == original_order

    def test_receipt_marks_what_can_still_be_issued(self):
        batch = submit_summer()
        bid = batch["batch"]["id"]
        award_service.process_batch(bid)
        receipt = award_service.get_receipt(bid)["receipt"]
        assert receipt["已交付"] == 3
        assert len(receipt["可继续核对"]) == 3


class TestIssuing:
    def _delivered_batch(self) -> dict:
        batch = submit_summer()
        award_service.process_batch(batch["batch"]["id"])
        return batch

    def test_issue_requires_delivery_receipt(self):
        batch = submit_summer()
        item = batch["items"][0]
        result = award_service.issue_item(item["id"])
        assert not result["ok"]
        assert "不能登记颁发" in result["message"]

    def test_issue_rejects_unrelated_receipt(self):
        batch = self._delivered_batch()
        winter = award_service.submit_batch(event=WINTER_EVENT)
        assert winter["ok"]
        champion = batch["items"][0]
        result = award_service.issue_item(champion["id"], receipt_id=winter["receipt"]["id"])
        assert not result["ok"]
        assert "无关联" in result["message"]

    def test_issue_links_certificate_to_receipt(self):
        batch = self._delivered_batch()
        champion = next(item for item in batch["items"] if item["名次"] == "1")
        receipt = award_service.get_receipt(batch["batch"]["id"])["receipt"]
        result = award_service.issue_item(champion["id"], receipt_id=receipt["id"])
        assert result["ok"]
        certificate = result["certificate"]
        assert certificate["status"] == "已颁发"
        assert certificate["颁发回执"] == receipt["id"]
        assert certificate["处理回次"] == receipt["回次"]
        assert certificate["排名快照"]

    def test_two_champions_cannot_both_claim(self):
        batch = self._delivered_batch()
        champion = next(item for item in batch["items"] if item["名次"] == "1")
        assert award_service.issue_item(champion["id"])["ok"]

        # 人为造出第二份“已交付”的冠军件，并让回执把它列为已交付，模拟数据冲突
        forging = dict(champion)
        forging.update({
            "id": 999,
            "队伍名称": "冒领队",
            "status": "已交付",
            "当前有效": True,
            "关联证书id": None,
        })
        store.rows("award_item").append(forging)
        receipt = store.find("award_receipt", award_service.get_receipt(batch["batch"]["id"])["receipt"]["id"])
        fake_row = dict(receipt["items"][0])
        fake_row.update({
            "奖项id": 999,
            "队伍名称": "冒领队",
            "状态": "已交付",
            "变更类型": "既成印件",
            "当前有效": True,
            "处理回次": receipt["回次"],
        })
        receipt["items"].append(fake_row)

        second = award_service.issue_item(999, receipt_id=receipt["id"])
        assert not second["ok"]
        assert "冠军" in second["message"]

        window = award_service.pending_issues(SUMMER_EVENT)
        champions = [item for item in window["items"] if item["证书类型"] == "冠军证书"]
        assert len(champions) == 1
        assert champions[0]["队伍名称"] == "冒领队"
        assert champions[0]["当前冠军证"] is False
        assert champions[0]["可登记颁发"] is False

    def test_certificate_issue_routes_to_award(self):
        batch = self._delivered_batch()
        champion = next(item for item in batch["items"] if item["名次"] == "1")
        award_service.issue_item(champion["id"])
        certificate_id = award_service.get_item(champion["id"])["item"]["关联证书id"]
        duplicate = award_service.issue_by_certificate(certificate_id)
        assert not duplicate["ok"]
        assert "已经登记颁发" in duplicate["message"]

    def test_certificate_without_award_link_is_rejected(self):
        result = award_service.issue_by_certificate(5)
        assert not result["ok"]
        assert "没有关联颁奖办理记录" in result["message"]


class TestPrintRoom:
    def test_order_lookup_reports_printing_and_reuse(self):
        batch = submit_summer()
        order_id = orders_by_team(batch)["甲队"]
        order = award_service.get_order(order_id)["order"]
        assert order["是否还需出印"] is True
        assert order["可复用"] is False

        award_service.stop_order(order_id)
        stopped = award_service.get_order(order_id)["order"]
        assert stopped["是否还需出印"] is False
        assert stopped["可复用"] is True
        assert stopped["废件"]["交回状态"] == "无需交回"

    def test_retarget_stopped_order_to_next_item(self):
        batch = submit_summer(["101", "102", "103"])
        order_id = orders_by_team(batch)["甲队"]
        award_service.stop_order(order_id)
        retarget = award_service.retarget_order(order_id, 2)
        assert retarget["ok"]
        assert retarget["new_order"]["复用自工单"] == order_id
        assert award_service.get_order(order_id)["order"]["可复用"] is False

    def test_return_waste_requires_printed_waste(self):
        batch = submit_summer()
        order_id = orders_by_team(batch)["甲队"]
        assert not award_service.return_waste(order_id)["ok"]

    def test_summary_counts_needs_printing(self):
        submit_summer()
        summary = award_service.summary(SUMMER_EVENT)
        assert summary["batch_count"] == 1
        assert summary["print_orders"] == 3
        assert summary["needs_printing"] == 3
