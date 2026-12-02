import json
import unittest
from pathlib import Path

import texts

LANG = Path(__file__).resolve().parent.parent / "lang"


class LanguageFilesTest(unittest.TestCase):
    def test_english_and_dutch_are_available(self):
        self.assertEqual(texts.languages(), ["en", "nl"])

    def test_every_language_has_the_same_texts_as_english(self):
        # Given the English file as the reference
        english = json.loads((LANG / "en.json").read_text(encoding="utf-8"))

        # Then every other language has exactly the same keys in each section
        for path in LANG.glob("*.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            for section in ("panel", "web"):
                with self.subTest(language=path.stem, section=section):
                    self.assertEqual(set(data.get(section, {})), set(english.get(section, {})))

    def test_an_unknown_language_names_the_available_ones(self):
        with self.assertRaisesRegex(ValueError, "en, nl"):
            texts.load("xx")

    def test_placeholders_are_filled_in_with_their_format(self):
        self.assertEqual(texts.load("en")("peak", kw=3.14), "peak 3.1 kW")
