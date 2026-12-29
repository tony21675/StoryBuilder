from __future__ import annotations

import unittest

from builder.writer_instructions import (
    build_novel_writing_context,
    build_planner_system_prompt,
    build_writer_system_prompt,
)


class WriterInstructionTests(unittest.TestCase):
    def test_writer_contract_prefers_natural_prose_without_imposing_a_fixed_voice(self):
        prompt = build_writer_system_prompt().casefold()
        self.assertIn("natural, clear, readable fiction", prompt)
        self.assertIn("avoid stacked metaphors", prompt)
        self.assertIn("do not explain an emotion", prompt)
        self.assertIn("do not impose a different narrative style", prompt)
        self.assertIn("specific scene tone", prompt)
        self.assertNotIn("third-person past tense", prompt)
        self.assertNotIn("close third-person", prompt)

    def test_planner_is_not_instructed_to_write_manuscript_prose(self):
        prompt = build_planner_system_prompt().casefold()
        self.assertIn("scene planner", prompt)
        self.assertIn("not to write the manuscript", prompt)
        self.assertIn("only source of required events", prompt)

    def test_novel_context_combines_creative_direction_and_writing_preferences(self):
        context = build_novel_writing_context({
            "creative_direction": {
                "genres": ["Crime"],
                "moods": ["Gritty"],
                "audience": "Adult",
                "explicit_adult_content": False,
            },
            "writing_preferences": "Chapter One opens with an ordinary school day.",
        })
        self.assertIn("Crime guidance:", context)
        self.assertIn("Gritty", context)
        self.assertIn("HOW THIS NOVEL SHOULD READ", context)
        self.assertIn("ordinary school day", context)

    def test_novel_context_handles_missing_or_invalid_story_bible(self):
        self.assertEqual(build_novel_writing_context(None), "")
        context = build_novel_writing_context({"writing_preferences": "  "})
        self.assertNotIn("HOW THIS NOVEL SHOULD READ", context)
        self.assertIn("Explicit adult content is not enabled", context)


if __name__ == "__main__":
    unittest.main()
