import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from backend.agent.jiangsu import JiangsuCatalog, RecommendationQuery, ResearchProfile
from backend.agent.store import DraftStore


class JiangsuCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.store = DraftStore(str(Path(cls.directory.name) / "test.sqlite"))
        cls.catalog = JiangsuCatalog(cls.store)
        cls.catalog.setup()

    def find(self, first, electives, school, keyword, rank=None):
        return self.catalog.recommend(RecommendationQuery(
            first_subject=first, electives=electives, college=school, keyword=keyword, rank=rank,
        ))

    def test_chemistry_required_and_rank_is_school_published(self):
        self.assertEqual(0, self.find("物理", ["生物", "地理"], "wuxi", "计算机")["total"])
        result = self.find("物理", ["化学", "生物"], "wuxi", "计算机", 90_000)["items"][0]
        self.assertEqual("计算机科学与技术", result["major"])
        self.assertEqual(["化学"], result["required_electives"])
        self.assertEqual(91_584, result["reference"]["rank"])
        self.assertEqual(1_584, result["reference"]["rank_difference"])
        self.assertEqual("专业录取", result["reference"]["level"])

    def test_two_electives_and_same_score_band(self):
        self.assertEqual(0, self.find("历史", ["思想政治", "生物"], "suda", "汉语言文学")["total"])
        result = self.find("历史", ["思想政治", "地理"], "suda", "汉语言文学", 1630)
        card = next(item for item in result["items"] if item["group_code"] == "07")
        ref = card["reference"]
        self.assertEqual(2026, ref["year"])
        self.assertEqual((1584, 1679), (ref["rank_low"], ref["rank"]))
        self.assertEqual(0, ref["rank_difference"])
        self.assertIn("jseea.cn", ref["rank_source"]["url"])

    def test_restart_does_not_duplicate_import(self):
        self.catalog.setup()
        with self.store.connection() as connection:
            count = connection.execute("SELECT count(*) FROM jiangsu_plans").fetchone()[0]
        self.assertEqual(247, count)

    def test_invalid_electives_are_rejected(self):
        with self.assertRaises(ValidationError):
            self.find("物理", ["化学", "化学"], "wuxi", "")

    def test_conversation_asks_for_one_missing_field(self):
        profile = ResearchProfile()
        _, replies = profile.advance("查江苏本科批")
        self.assertEqual(["物理", "历史"], replies)
        profile.advance("物理")
        reply, replies = profile.advance("化学")
        self.assertIn("另一门", reply)
        self.assertNotIn("化学", replies)
        profile.advance("生物")
        profile.advance("位次3万，想看计算机专业")
        self.assertEqual(("物理", ["化学", "生物"], 30_000, "计算机"), (
            profile.first_subject, profile.electives, profile.rank, profile.keyword
        ))
