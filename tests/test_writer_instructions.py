from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from builder.writer_instructions import (
    build_novel_writing_context,
    load_novel_writing_guide,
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

    def test_loads_complete_writing_guide_from_novel_root(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            package = Path(temp_dir)
            guide_text = "# Writing Guide\n\nUse plain, natural prose.\n"
            (package / "WRITING_GUIDE.md").write_text(guide_text, encoding="utf-8")
            loaded = load_novel_writing_guide(package)
        self.assertEqual(loaded, guide_text.strip())

    def test_missing_or_unreadable_writing_guide_is_optional(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            package = Path(temp_dir)
            self.assertEqual(load_novel_writing_guide(package), "")
            (package / "WRITING_GUIDE.md").write_bytes(bytes([255, 254, 255]))
            self.assertEqual(load_novel_writing_guide(package), "")

    def test_novel_context_includes_writing_guide_separately_from_preferences(self):
        context = build_novel_writing_context(
            {"writing_preferences": "Keep the opening relaxed."},
            writing_guide="# Writing Guide\n\nAvoid ornamental prose.",
        )
        self.assertIn("NOVEL WRITING GUIDE", context)
        self.assertIn("Avoid ornamental prose.", context)
        self.assertIn("HOW THIS NOVEL SHOULD READ", context)
        self.assertIn("Keep the opening relaxed.", context)



if __name__ == "__main__":
    unittest.main()
