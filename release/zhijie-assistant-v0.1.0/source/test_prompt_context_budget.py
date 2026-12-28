import json
import unittest

from multimind.production.context import prompt_context
from multimind.production.contracts import CanonicalStateSnapshot
from multimind.production.context import compile_writer_context


class PromptContextBudgetTests(unittest.TestCase):
    def test_long_entity_history_is_ranked_for_writer_prompt(self):
        entities = {}
        for index in range(40):
            ident = f"p{index}"
            entities[ident] = {
                "id": ident, "kind": "人物", "label": f"人物{index}",
                "components": {
                    f"event_{n}": {"value": {"内容": "历史事件" * 40,
                                                "章": n}, "as_of": n}
                    for n in range(12)
                },
            }
        snapshot = CanonicalStateSnapshot("run", 40, entities, (), (), ())
        context = compile_writer_context(
            snapshot, chapter=41, task="续写", recent_text="人物39刚刚作出选择",
        )
        payload = prompt_context(context, role="writer", max_chars=4000)
        self.assertLess(len(json.dumps(payload, ensure_ascii=False)), 20000)
        self.assertLessEqual(len(payload["known_entities"]), 20)
        self.assertIn("人物39", [row["label"] for row in payload["known_entities"]])


if __name__ == "__main__":
    unittest.main()
