import unittest
from brief import summarize


def source(text, i, chat="lab", sender="Li", kind=1, day=13):
    return dict(content=text, id=str(i), conversation=chat, sender=sender, kind=kind,
                sender_status="resolved", sent_at=i, sent_at_text=f"2026-12-{day}T18:00:00+08:00")


def brief(*texts):
    return summarize({f"m{i}": source(text, i) for i, text in enumerate(texts, 1)})


class BriefTests(unittest.TestCase):
    def test_correction_across_pages_retains_both_references(self):
        data = brief("明天下午三点开组会。", *(["收到"] * 2000), "组会改到下午四点。")
        self.assertEqual(len(data["items"]), 1)
        self.assertEqual(data["items"][0]["kind"], "change")
        self.assertEqual(data["items"][0]["evidence"], ["m1", "m2002"])
        self.assertEqual(data["folded"], 2000)

    def test_numbered_notice_is_not_a_single_task(self):
        result = brief("1、请上传实验材料 2、组会改到周三 3、答辩地点另行通知")
        self.assertEqual([r["kind"] for r in result["items"]], ["change", "todo", "uncertain"])
        self.assertTrue(all(r["evidence"] == ["m1"] for r in result["items"]))

    def test_related_deadline_qualifier_stays_with_request(self):
        data = brief("今晚八点截止，请提交实验报告。")
        self.assertEqual(len(data["items"]), 1)
        self.assertIn("实验报告", data["items"][0]["text"])

    def test_multiple_actions_with_independent_topics(self):
        data = brief("请核对名单，组会换到周三。收到！")
        self.assertEqual([r["kind"] for r in data["items"]], ["change", "todo"])

    def test_dates_and_negation_are_not_list_numbers_or_tasks(self):
        data = brief("12、13号有考试。无需参加，请提交材料的同学忽略。")
        self.assertIn("12、13号有考试", str(data["items"]))
        self.assertNotIn("todo", [row["kind"] for row in data["items"]])

    def test_busy_reader(self):
        data = brief("明天下午三点开组会。", "记得周五之前提交实验报告。",
                     "组会时间改成下午四点了。", "晚上一起去吃火锅。")
        self.assertEqual([r["kind"] for r in data["items"]], ["urgent", "change"])
        self.assertEqual(data["items"][1]["evidence"], ["m1", "m3"])
        self.assertNotIn("三点", str(data["items"]))
        self.assertEqual(data["folded"], 1)

    def test_contextual_followup(self):
        data = brief("明天下午三点交实验报告。", "时间改成下午四点，以这条为准。")
        self.assertEqual(len(data["items"]), 1)
        self.assertIn("实验报告", data["items"][0]["text"])
        self.assertEqual(data["items"][0]["evidence"], ["m1", "m2"])

    def test_ambiguous_change_leaves_both_plans_visible(self):
        data = brief("明天下午三点开组会", "今天五点面试", "时间改成四点")
        self.assertEqual(len(data["items"]), 3)
        self.assertEqual(data["items"][0]["evidence"], ["m3"])

    def test_same_subject_multiple_candidates(self):
        data = brief("明天三点开组会", "后天五点开组会", "组会改到四点")
        self.assertEqual(len(data["items"]), 3)

    def test_cross_chat_day_and_sender(self):
        for values in [dict(chat="course"), dict(day=14), dict(sender="Xu")]:
            data = summarize({"a": source("明天三点组会", 1),
                              "b": source("组会改到四点", 2, **values)})
            self.assertEqual(len(data["items"]), 2)

    def test_repeated_messages_keep_references(self):
        data = brief("请提交材料。", "收到", "请提交材料！", "请提交材料")
        self.assertEqual(len(data["items"]), 1)
        self.assertEqual(data["items"][0]["evidence"], ["m1", "m3", "m4"])
        self.assertEqual(data["folded"], 1)

    def test_questions_and_negation(self):
        data = brief("需要提交吗？", "不用提交。", "已提交。", "收到", "今晚吃啥？")
        self.assertEqual([r["kind"] for r in data["items"]], ["uncertain", "decision", "decision"])

    def test_media_and_chatter_no_fake_conclusions(self):
        data = summarize({"a": source("截止", 1, kind=3), "b": source("好", 2)})
        self.assertEqual(data, dict(items=[], conversations=1, folded=2))

    def test_points_late_in_long_chat(self):
        data = brief(*(["收到"] * 530 + ["请确认参赛信息。"]))
        self.assertEqual(data["items"][0]["evidence"], ["m531"])
        self.assertEqual(data["items"][0]["kind"], "todo")

    def test_model_merge_across_batches(self):
        sources = {"a": source("回复", 1), "b": source("回复", 2)}
        groups = [{"items": [dict(text="今晚截止，回复报名", kind="todo", evidence=[ref])]}
                  for ref in sources]
        result = summarize(sources, groups)
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["evidence"], ["a", "b"])
        self.assertEqual(result["items"][0]["kind"], "urgent")

    def test_split_one_message_into_separate_points(self):
        data = brief("请提交材料。组会地点待定。")
        self.assertEqual([row["kind"] for row in data["items"]], ["todo", "uncertain"])
        self.assertEqual(data["folded"], 0)
