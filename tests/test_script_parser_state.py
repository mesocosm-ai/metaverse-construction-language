import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from mcl_sdk.domain.parser.script_parser import ScriptBlockParser


class ScriptBlockParserStateTests(unittest.TestCase):
    def test_parse_multiline_object_state_literal(self) -> None:
        source = """
<script>
state:
    report_form(Object): {
        "title": "",
        "content": "",
        "report_version": "",
        "update_mode": "人工更新"
    }
    selected_ids(List): [
        "a",
        "b"
    ]

def init:
    @flow:
        pass
</script>
""".strip()

        parser = ScriptBlockParser()
        script_ast = parser.parse(source)

        self.assertIsInstance(script_ast.state["report_form"], dict)
        self.assertEqual(script_ast.state["report_form"]["title"], "")
        self.assertEqual(script_ast.state["report_form"]["update_mode"], "人工更新")
        self.assertEqual(script_ast.state["selected_ids"], ["a", "b"])


if __name__ == "__main__":
    unittest.main()
