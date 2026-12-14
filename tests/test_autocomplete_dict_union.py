import ast
import sys
import unittest
from pathlib import Path
from unittest import mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.core.autocomplete_provider import AutocompleteProvider


class AutocompleteDictUnionTests(unittest.TestCase):
    def test_get_keys_survive_augmented_dict_union(self):
        for setup in (
            "config = dict(alpha=1)",
            "config = {'alpha': 1}",
            "class Custom(dict):\n    pass\nconfig = Custom(alpha=1)",
            "def complete():\n    config = dict(alpha=1)",
        ):
            indent = '    ' if setup.startswith('def ') else ''
            for argument in ('', "'a", "'b"):
                with self.subTest(setup=setup, argument=argument):
                    text = setup + '\n' + indent + "config |= {'beta': 2}\n"
                    text += indent + "config |= {'gamma': 3}\n"
                    text += indent + 'config.get(' + argument
                    items = AutocompleteProvider().get_completions(
                        text, text.count('\n') + 1, len(text.split('\n')[-1]),
                        namespace={}, static_only=True, fuzzy=False,
                    )
                    expected = ({'"alpha"', '"beta"', '"gamma"'} if not argument
                                else {"'alpha'"} if argument == "'a" else {"'beta'"})
                    self.assertEqual({item.name for item in items}, expected)

    def test_attribute_get_ignores_unrelated_local_update(self):
        cases = (
            (
                "same_method",
                "class Service:\n"
                "    def __init__(self, config):\n"
                "        self.config = {'host': 'localhost'}\n"
                "        config.update({'secret': 1})\n"
                "        self.config.get(\n",
                5,
                24,
                {'"host"'},
            ),
            (
                "later_method",
                "class Service:\n"
                "    def __init__(self, config):\n"
                "        self.config = {'host': 'localhost'}\n"
                "        config.update({'secret': 1})\n"
                "    def connect(self):\n"
                "        self.config.get(\n",
                6,
                24,
                {'"host"'},
            ),
            (
                "annotated_attribute",
                "class Service:\n"
                "    def __init__(self, config):\n"
                "        self.config: dict = {'host': 'localhost'}\n"
                "        config.update({'secret': 1})\n"
                "        self.config.get(\n",
                5,
                24,
                {'"host"'},
            ),
            (
                "class_body_bare_name_update_kept",
                "class Service:\n"
                "    config = {'host': 'localhost'}\n"
                "    config.update({'port': 80})\n"
                "    def connect(self):\n"
                "        self.config.get(\n",
                5,
                24,
                {'"host"', '"port"'},
            ),
        )
        provider = AutocompleteProvider()
        for label, text, line, column, expected in cases:
            with self.subTest(case=label):
                items = provider.get_completions(
                    text, line, column, namespace={}, static_only=True, fuzzy=False,
                )
                self.assertEqual({item.name for item in items}, expected)

    def test_semicolon_separated_update_position_filtering(self):
        cases = (
            (
                "post_cursor_update_excluded",
                "config = {'alpha': 1}\n"
                "config.get(); config.update({'after_cursor': 2})\n",
                2,
                11,
                {'"alpha"'},
            ),
            (
                "same_line_definition_and_update",
                "config = {'alpha': 1}; config.update({'beta': 2})\n"
                "config.get(\n",
                2,
                11,
                {'"alpha"', '"beta"'},
            ),
            (
                "all_three_on_one_line",
                "config = {'alpha': 1}; config.update({'beta': 2}); config.get(",
                1,
                62,
                {'"alpha"', '"beta"'},
            ),
            (
                "before_included_after_excluded_on_same_line",
                "config = {'alpha': 1}\n"
                "config.update({'before': 2}); config.get(); config.update({'after': 3})\n",
                2,
                41,
                {'"alpha"', '"before"'},
            ),
            (
                "multiple_updates_before_unclosed_get",
                "config = {'alpha': 1}\n"
                "config.update({'beta': 2}); config.update([('gamma', 3)], delta=4); config.get(",
                2,
                79,
                {'"alpha"', '"beta"', '"gamma"', '"delta"'},
            ),
            (
                "incomplete_try_inline_does_not_leak_post_cursor_update",
                "config = {'alpha': 1}\n"
                "try: config.update({'before': 2}); config.get(); config.update({'after': 3})\n",
                2,
                46,
                {'"alpha"'},
            ),
            (
                "incomplete_lambda_shadowing_does_not_leak",
                "config = {'alpha': 1}\n"
                "fn = lambda config: config.update({'shadowed': 2}) +\n"
                "config.get(\n",
                3,
                11,
                {'"alpha"'},
            ),
            (
                "incomplete_conditional_expr_does_not_leak",
                "config = {'alpha': 1}\n"
                "x = 1 if False else config.update({'in_else': 2}) +\n"
                "config.get(\n",
                3,
                11,
                {'"alpha"'},
            ),
            (
                "incomplete_if_else_branch_does_not_leak",
                "config = {'alpha': 1}\n"
                "if False: config.update({'branch': 2})\n"
                "else\n"
                "config.get(\n",
                4,
                11,
                {'"alpha"'},
            ),
            (
                "error_node_semicolon_prefix_before_trailing_syntax_error",
                "config = {'alpha': 1}\n"
                "config.update({'beta': 2}); config.get() +\n",
                2,
                39,
                {'"alpha"', '"beta"'},
            ),
            (
                "error_node_multiple_semicolon_prefixes_before_trailing_error",
                "config = {'alpha': 1}\n"
                "config.update({'beta': 2}); config.update({'gamma': 3}); x = 1 +\n"
                "config.get(\n",
                3,
                11,
                {'"alpha"', '"beta"', '"gamma"'},
            ),
            (
                "error_node_prefix_included_and_post_cursor_excluded",
                "config = {'alpha': 1}\n"
                "config.update({'before': 2}); config.get(); config.update({'after': 3}); x = 1 +\n",
                2,
                41,
                {'"alpha"', '"before"'},
            ),
            (
                "definition_on_error_line_does_not_leak_nested_lambda",
                "config = {'alpha': 1}; fn = lambda config: config.update({'shadowed': 2}) +\n"
                "config.get(\n",
                2,
                11,
                {'"alpha"'},
            ),
            (
                "definition_and_update_on_error_line_keeps_prefix_only",
                "config = {'alpha': 1}; config.update({'beta': 2}); fn = lambda config: config.update({'shadowed': 3}) +\n"
                "config.get(\n",
                2,
                11,
                {'"alpha"', '"beta"'},
            ),
            (
                "definition_on_error_line_still_reads_next_line_update",
                "config = {'alpha': 1}; x = 1 +\n"
                "config.update({'beta': 2})\n"
                "config.get(\n",
                3,
                11,
                {'"alpha"', '"beta"'},
            ),
        )
        provider = AutocompleteProvider()
        for label, text, line, column, expected in cases:
            with self.subTest(case=label):
                items = provider.get_completions(
                    text, line, column, namespace={}, static_only=True, fuzzy=False,
                )
                self.assertEqual({item.name for item in items}, expected)

    def test_bracket_keys_for_object_attributes_and_chained_receivers(self):
        cases = (
            (
                "class_attr_empty_brackets",
                'class Test():\n'
                '    data = {"name": "carlos", "surname": "rico adega"}\n'
                't = Test()\n'
                't.data[]',
                4,
                7,
                {'"name"', '"surname"'},
            ),
            (
                "class_attr_quoted_prefix_single",
                'class Test():\n'
                '    data = {"name": "carlos", "surname": "rico adega"}\n'
                't = Test()\n'
                "t.data['n']",
                4,
                9,
                {"'name'"},
            ),
            (
                "class_attr_quoted_prefix_double",
                'class Test():\n'
                '    data = {"name": "carlos", "surname": "rico adega"}\n'
                't = Test()\n'
                't.data["s"]',
                4,
                9,
                {'"surname"'},
            ),
            (
                "instance_attr_from_init",
                "class Test:\n"
                "    def __init__(self):\n"
                "        self.data = {'name': 'carlos', 'surname': 'rico'}\n"
                "t = Test()\n"
                "t.data[]",
                5,
                7,
                {'"name"', '"surname"'},
            ),
            (
                "self_attr_same_method_and_other_method",
                "class Test:\n"
                "    def __init__(self):\n"
                "        self.data = {'host': 'localhost'}\n"
                "        self.data.update({'port': 80})\n"
                "        self.data['tls'] = True\n"
                "    def connect(self):\n"
                "        self.data[]",
                7,
                18,
                {'"host"', '"port"', '"tls"'},
            ),
            (
                "self_attr_ignores_unrelated_local_update_in_brackets",
                "class Service:\n"
                "    def __init__(self, config):\n"
                "        self.config = {'host': 'localhost'}\n"
                "        config.update({'secret': 1})\n"
                "        self.config[]",
                5,
                20,
                {'"host"'},
            ),
            (
                "self_attr_from_function_call_preserves_jedi_keys",
                "def make_dict():\n"
                "    return {'alpha': 1}\n"
                "class T:\n"
                "    def __init__(self):\n"
                "        self.data = make_dict()\n"
                "        self.data[]",
                6,
                18,
                {'"alpha"'},
            ),
            (
                "self_attr_conditional_branch_preserves_both",
                "class T:\n"
                "    def __init__(self, cond):\n"
                "        self.data = {'a': 1}\n"
                "        if cond:\n"
                "            self.data = {'branch': 2}\n"
                "        self.data[]",
                6,
                18,
                {'"a"', '"branch"'},
            ),
            (
                "chained_attribute_and_mutations",
                "class Inner:\n"
                "    data = {'k1': 1}\n"
                "class Outer:\n"
                "    inner = Inner()\n"
                "o = Outer()\n"
                "o.inner.data.update({'k2': 2})\n"
                "o.inner.data['k3'] = 3\n"
                "o.inner.data |= {'k4': 4}\n"
                "o.inner.data[]",
                9,
                13,
                {'"k1"', '"k2"', '"k3"', '"k4"'},
            ),
            (
                "instance_reassignment_resets_prior_mutations",
                "class Test:\n"
                "    data = {'base': 1}\n"
                "t = Test()\n"
                "t.data.update({'stale': 2})\n"
                "t = Test()\n"
                "t.data[]",
                6,
                7,
                {'"base"'},
            ),
            (
                "attribute_rebound_replaces_class_keys",
                "class Test:\n"
                "    data = {'old': 1}\n"
                "t = Test()\n"
                "t.data = {'fresh': 2}\n"
                "t.data.update({'extra': 3})\n"
                "t.data[]",
                6,
                7,
                {'"fresh"', '"extra"'},
            ),
            (
                "attribute_rebound_with_union_keeps_old_and_new",
                "class Test:\n"
                "    data = {'name': 'carlos'}\n"
                "t = Test()\n"
                "t.data = t.data | {'surname': 'rico'}\n"
                "t.data[]",
                5,
                7,
                {'"name"', '"surname"'},
            ),
            (
                "compound_receivers_in_brackets",
                "class H:\n"
                "    data = {'real': 1}\n"
                "def f():\n"
                "    return H()\n"
                "f().data[]",
                5,
                9,
                {'"real"'},
            ),
            (
                "space_before_bracket",
                "class Test:\n"
                "    data = {'name': 'carlos'}\n"
                "t = Test()\n"
                "t.data []",
                4,
                8,
                {'"name"'},
            ),
            (
                "fstring_with_bracket_key",
                "class Test:\n"
                "    data = {'name': 'carlos'}\n"
                "t = Test()\n"
                "s = f\"{t.data['n]}\"",
                4,
                16,
                {"'name'"},
            ),
            (
                "lhs_subscript_assignment_completion",
                "config = {'alpha': 1, 'beta': 2}\n"
                "config[] = 10",
                2,
                7,
                {'"alpha"', '"beta"'},
            ),
        )
        provider = AutocompleteProvider()
        for label, text, line, column, expected in cases:
            with self.subTest(case=label):
                items = provider.get_completions(
                    text, line, column, namespace={}, static_only=True, fuzzy=False,
                )
                self.assertEqual({item.name for item in items}, expected)

    def test_bracket_and_get_keys_across_update_syntaxes(self):
        setups = (
            (
                "update_dict_literal",
                "aconfig = dict(alpha=1)\naconfig.update({'beta': 2})\n",
                {'"alpha"', '"beta"'},
            ),
            (
                "update_kwargs",
                "aconfig = dict(alpha=1)\naconfig.update(beta=2)\n",
                {'"alpha"', '"beta"'},
            ),
            (
                "update_pairs",
                "aconfig = dict(alpha=1)\naconfig.update([('beta', 2), ['gamma', 3]])\n",
                {'"alpha"', '"beta"', '"gamma"'},
            ),
            (
                "update_variable",
                "extra = {'beta': 2}\naconfig = dict(alpha=1)\naconfig.update(extra)\n",
                {'"alpha"', '"beta"'},
            ),
            (
                "augmented_union_literal",
                "aconfig = dict(alpha=1)\naconfig |= {'beta': 2}\n",
                {'"alpha"', '"beta"'},
            ),
            (
                "augmented_union_dict_ctor",
                "aconfig = dict(alpha=1)\naconfig |= dict(beta=2)\n",
                {'"alpha"', '"beta"'},
            ),
            (
                "binary_union_self",
                "aconfig = {'alpha': 1}\naconfig = aconfig | {'beta': 2}\n",
                {'"alpha"', '"beta"'},
            ),
            (
                "binary_union_other",
                "base = {'alpha': 1}\naconfig = base | {'beta': 2}\n",
                {'"alpha"', '"beta"'},
            ),
            (
                "dict_unpacking",
                "base = {'alpha': 1}\naconfig = {**base, 'beta': 2}\n",
                {'"alpha"', '"beta"'},
            ),
            (
                "dict_ctor_pairs",
                "aconfig = dict([('alpha', 1), ('beta', 2)])\n",
                {'"alpha"', '"beta"'},
            ),
            (
                "setdefault_key",
                "aconfig = dict(alpha=1)\naconfig.setdefault('beta', 2)\n",
                {'"alpha"', '"beta"'},
            ),
            (
                "subscript_assignment",
                "aconfig = dict(alpha=1)\naconfig['beta'] = 2\n",
                {'"alpha"', '"beta"'},
            ),
            (
                "self_update_cycle_terminates",
                "aconfig = {'alpha': 1}\naconfig.update(aconfig)\n",
                {'"alpha"'},
            ),
        )
        provider = AutocompleteProvider()
        for label, setup, expected in setups:
            for suffix, offset in (('aconfig[]', 8), ('aconfig.get()', 12)):
                with self.subTest(case=label, syntax=suffix):
                    text = setup + suffix
                    line = text.count('\n') + 1
                    items = provider.get_completions(
                        text, line, offset, namespace={}, static_only=True, fuzzy=False,
                    )
                    self.assertEqual({item.name for item in items}, expected)

    def test_non_dict_brackets_and_unquoted_variables_fall_through(self):
        provider = AutocompleteProvider()
        cases = (
            ("list_index_var", "items = [1, 2]\nidx = 0\nitems[id]", 3, 8, "idx"),
            ("dict_type_annotation", "x: dict[st]", 1, 10, "str"),
            ("list_literal", "return [pr]", 1, 10, "print"),
            ("unquoted_var_in_dict_subscript", "config = {'alpha': 1}\nkey_name = 'alpha'\nconfig[key_]", 3, 11, "key_name"),
        )
        for label, text, line, column, expected_name in cases:
            with self.subTest(case=label):
                items = provider.get_completions(
                    text, line, column, namespace={}, static_only=True, fuzzy=False,
                )
                self.assertIn(expected_name, {item.name for item in items})

    def test_live_object_attribute_brackets_and_empty_live_dict(self):
        class Holder:
            data = {'name': 'carlos', 'surname': 'rico'}

        provider = AutocompleteProvider()
        items = provider.get_completions(
            "t.data[]", 1, 7, namespace={'t': Holder()}, runtime_only=True, fuzzy=False,
        )
        self.assertEqual({item.name for item in items}, {'"name"', '"surname"'})

        # Empty live dict returns None in runtime_only mode so static worker does not supply stale keys.
        stale = provider.get_completions(
            "config = {'stale': 1}\nconfig[]", 2, 7,
            namespace={'config': {}}, runtime_only=True, fuzzy=False,
        )
        self.assertIsNone(stale)

        # Live dict inside comment or non-f-string text must not trigger live dict completion.
        in_fstring = provider.get_completions(
            's = f"{config[\'a', 1, 16,
            namespace={'config': {'alpha': 1}}, runtime_only=True, fuzzy=False,
        )
        self.assertEqual({item.name for item in in_fstring}, {"'alpha'"})

        # F-string nested quotes, comments after f-strings, and multiline plain strings.
        ns = {'config': {'alpha': 1}}
        self.assertEqual(
            provider.get_completions("s = f\"{'{'}\" # config['a", 1, 24, namespace=ns, runtime_only=True, fuzzy=False),
            [],
        )
        self.assertEqual(
            provider.get_completions('s = """\nconfig[\n"""', 2, 7, namespace=ns, runtime_only=True, fuzzy=False),
            [],
        )
        self.assertEqual(
            provider.get_completions('s = """\nconfig.get(\n"""', 2, 11, namespace=ns, runtime_only=True, fuzzy=False),
            [],
        )
        close_brace_live = provider.get_completions(
            "s = f\"{'}' + config['a']\"", 1, 22, namespace=ns, runtime_only=True, fuzzy=False,
        )
        self.assertEqual([(i.name, i.complete) for i in close_brace_live], [("'alpha'", None)])
        multiline_fstring = provider.get_completions(
            "s = f'''hello\n{config['a'''", 2, 10, namespace=ns, runtime_only=True, fuzzy=False,
        )
        self.assertEqual([(i.name, i.complete) for i in multiline_fstring], [("'alpha'", None)])

    def test_quoted_dict_key_detection_ignores_closed_string_literals(self):
        self.assertFalse(AutocompleteProvider.is_in_quoted_dict_key("if ch == '[' and my_va", 1, 22))
        self.assertFalse(AutocompleteProvider.is_in_quoted_dict_key('x = text.strip("[") + my_va', 1, 27))
        self.assertFalse(AutocompleteProvider.is_in_quoted_dict_key('if s.endswith(".get(") and my_va', 1, 32))
        self.assertTrue(AutocompleteProvider.is_in_quoted_dict_key("config['al", 1, 10))
        self.assertTrue(AutocompleteProvider.is_in_quoted_dict_key("config.get('al", 1, 14))
        self.assertFalse(AutocompleteProvider.is_in_quoted_dict_key("config[al", 1, 9))

        provider = AutocompleteProvider()
        items = provider.get_completions(
            'my_var = 1\nif s.endswith(".get(") and my_va',
            2,
            32,
            namespace={},
            static_only=True,
            fuzzy=False,
        )
        self.assertIn("my_var", {item.name for item in items})

    def test_rebind_unpacking_control_flow_nonliteral_and_alias_edge_cases(self):
        cases = (
            (
                "rebind_empty_dict_clears_class_keys",
                "class Test:\n    data = {'old': 1}\nt = Test()\nt.data = {}\nt.data[]",
                5, 7, set(),
            ),
            (
                "rebind_empty_dict_ctor_clears_class_keys",
                "class Test:\n    data = {'old': 1}\nt = Test()\nt.data = dict()\nt.data[]",
                5, 7, set(),
            ),
            (
                "rebind_annassign_empty_dict",
                "class Test:\n    data = {'old': 1}\nt = Test()\nt.data: dict = {}\nt.data[]",
                5, 7, set(),
            ),
            (
                "rebind_then_self_union_keeps_fresh_not_old",
                "class Test:\n    data = {'old': 1}\nt = Test()\nt.data = {'fresh': 2}\nt.data = t.data | {'extra': 3}\nt.data[]",
                6, 7, {'"fresh"', '"extra"'},
            ),
            (
                "cross_class_tuple_unpack_resets_override",
                "class A:\n    data = {'from_a': 1}\nclass B:\n    data = {'from_b': 2}\nt = A()\nt.data = {'override_a': 3}\n_, t = 0, B()\nt.data[]",
                8, 7, {'"from_b"'},
            ),
            (
                "chained_instance_reassignment_resets_mutations",
                "class Test:\n    data = {'base': 1}\nt = Test()\nt.data.update({'stale': 2})\nx = t = Test()\nt.data[]",
                6, 7, {'"base"'},
            ),
            (
                "chained_attribute_rebind",
                "class Test:\n    data = {'old': 1}\nt = Test()\na = t.data = {'fresh': 2}\nt.data[]",
                5, 7, {'"fresh"'},
            ),
            (
                "tuple_unpack_attribute_rebind",
                "class Test:\n    data = {'old': 1}\nt = Test()\nt.data = {'first': 1}\nt.data, x = {'second': 2}, 1\nt.data[]",
                6, 7, {'"second"'},
            ),
            (
                "method_update_sub_then_augmented_union",
                "class Test:\n    def __init__(self):\n        self.data = {'base': 1}\n    def run(self):\n        self.data.update({'added': 2})\n        self.data['extra'] = 3\n        self.data |= {'union': 4}\n        self.data[]",
                8, 18, {'"base"', '"added"', '"extra"', '"union"'},
            ),
            (
                "class_attr_plus_init_update_and_augmented_union",
                "class Test:\n    data = {'from_class': 1}\n    def __init__(self):\n        self.data.update({'added': 2})\n        self.data |= {'union': 3}\n        self.data[]",
                6, 18, {'"from_class"', '"added"', '"union"'},
            ),
            (
                "inherited_class_attr_plus_init_augmented_union",
                "class Base:\n    data = {'from_base': 0}\nclass Test(Base):\n    def __init__(self):\n        self.data |= {'union': 3}\n        self.data[]",
                6, 18, {'"from_base"', '"union"'},
            ),
            (
                "enclosing_if_block_keeps_outer_mutations",
                "class Test:\n    data = {'base': 1}\nt = Test()\nt.data.update({'added': 2})\nif True:\n    t.data[]",
                6, 11, {'"base"', '"added"'},
            ),
            (
                "enclosing_for_block_keeps_outer_rebind",
                "class Test:\n    data = {'old': 1}\nt = Test()\nt.data = {'fresh': 2}\nfor _ in range(1):\n    t.data[]",
                6, 11, {'"fresh"'},
            ),
            (
                "non_literal_values_in_dict_ctor_and_update",
                "val = 123\nclass Test:\n    data = {'old': 1}\nt = Test()\nt.data = dict({'fresh': val})\nt.data.update({'extra': val})\nt.data.update([('pair', val)])\nt.data[]",
                8, 7, {'"fresh"', '"extra"', '"pair"'},
            ),
            (
                "update_with_dict_unpacking",
                "base = {'alpha': 1}\nconfig = {'init': 0}\nconfig.update({**base, 'beta': 2})\nconfig[]",
                4, 7, {'"init"', '"alpha"', '"beta"'},
            ),
            (
                "alias_delta_upper_pos_keeps_intermediate_update",
                "base = {'a': 1}\ncopy1 = base\nbase.update({'b': 2})\ncopy2 = base\nresult = copy1 | copy2\nresult[]",
                6, 7, {'"a"', '"b"'},
            ),
            (
                "queued_var_update_preserved_before_reassignment",
                "extra = {'from_var': 2}\nclass Test:\n    def __init__(self):\n        self.data = {'base': 1}\n        self.data.update(extra)\n        self.data.update({'from_lit': 3})\n        self.data = {'later': 4}\n    def run(self):\n        self.data[]",
                9, 18, {'"base"', '"from_var"', '"from_lit"', '"later"'},
            ),
        )
        provider = AutocompleteProvider()
        for label, text, line, column, expected in cases:
            with self.subTest(case=label):
                items = provider.get_completions(
                    text, line, column, namespace={}, static_only=True, fuzzy=False,
                )
                self.assertEqual({item.name for item in items}, expected)

    def test_rightmost_key_match_format_spec_backslash_and_mro_shadowing(self):
        provider = AutocompleteProvider()

        # Rightmost dict lookup must not be hijacked by an earlier string containing [ or .get(.
        self.assertTrue(AutocompleteProvider.is_in_quoted_dict_key('''if ch == '[' and config["b''', 1, 26))
        self.assertTrue(AutocompleteProvider.is_in_quoted_dict_key('''x = "foo.get(" + config.get('a''', 1, 30))
        rightmost_cases = (
            ("str_get_then_real_get", "config = {'alpha': 1}\nx = \"foo.get(\" + config.get('a", 2, 30, {"'alpha'"}),
            ("str_bracket_then_real_double_quote", "config = dict(alpha=1)\nconfig.update({'beta': 2})\nif ch == '[' and config[\"b", 3, 26, {'"beta"'}),
            ("str_bracket_then_real_single_quote", "config = dict(alpha=1)\nconfig.update({'beta': 2})\nx = \"foo[\" + config['b", 3, 22, {"'beta'"}),
            ("str_get_then_real_bracket", "config = dict(alpha=1)\nconfig.update({'beta': 2})\nx = \"foo.get(\" + config['b", 3, 26, {"'beta'"}),
            ("fstring_hash_format_spec_get", "config = {'alpha': 1}\ns = f\"{n:#x}\"; config.get('a", 2, 28, {"'alpha'"}),
            ("fstring_hash_format_spec_bracket", "config = dict(alpha=1)\nconfig.update({'beta': 2})\ns = f\"{n:#x}\" + config['b", 3, 25, {"'beta'"}),
            ("fstring_quote_fill_format_spec", "config = {'alpha': 1}\ns = f\"{x:'<5}\"; config.get('a", 2, 29, {"'alpha'"}),
            (
                "subclass_override_does_not_leak_base_on_augmented_union",
                "class Base:\n    data = {'stale_base': 0}\nclass Test(Base):\n    data = {'override_class': 1}\n    def __init__(self):\n        self.data |= {'union': 2}\n        self.data[]",
                7, 18, {'"override_class"', '"union"'},
            ),
            (
                "init_assign_shadows_class_and_base_on_augmented_union",
                "class Base:\n    data = {'stale_base': 0}\nclass Test(Base):\n    data = {'stale_class': 1}\n    def __init__(self):\n        self.data = {'from_init': 2}\n        self.data |= {'union': 3}\n        self.data[]",
                8, 18, {'"from_init"', '"union"'},
            ),
            (
                "init_assign_shadows_base_when_augmented_union_in_nested_if",
                "class Base:\n    data = {'stale_base': 0}\nclass Test(Base):\n    def __init__(self, cond):\n        self.data = {'from_init': 1}\n        if cond:\n            self.data |= {'union': 2}\n            self.data[]",
                8, 22, {'"from_init"', '"union"'},
            ),
            (
                "init_assign_shadows_base_when_augmented_union_in_other_method",
                "class Base:\n    data = {'stale_base': 0}\nclass Test(Base):\n    def __init__(self):\n        self.data = {'from_init': 1}\n    def run(self):\n        self.data |= {'union': 2}\n        self.data[]",
                8, 18, {'"from_init"', '"union"'},
            ),
            (
                "inner_if_mutation_kept_when_outer_init_defines_attr",
                "class Test:\n    def __init__(self, cond):\n        self.data = {'base': 1}\n        if cond:\n            self.data.update({'in_if': 2})\n            self.data[]",
                6, 22, {'"base"', '"in_if"'},
            ),
            (
                "raw_fstring_backslash_before_open_brace",
                "config = {'alpha': 1, 'beta': 2}\ns = rf\"C:\\{config['a",
                2, 20, {"'alpha'"},
            ),
            (
                "raw_fstring_backslash_before_escaped_brace_and_expr",
                "config = {'alpha': 1, 'beta': 2}\ns = rf\"\\{{{config['a",
                2, 20, {"'alpha'"},
            ),
            (
                "multiline_raw_fstring_backslash_brace_without_triple_quote_on_line",
                "config = {'alpha': 1}\ns = rf\"\"\"C:\\\n\\{config['a\n\"\"\"",
                3, 11, {"'alpha'"},
            ),
            (
                "fstring_backslash_before_open_brace",
                "config = {'alpha': 1, 'beta': 2}\ns = f\"\\{config['b",
                2, 17, {"'beta'"},
            ),
            (
                "bare_call_returned_dict_keeps_base_keys_after_subscript_assign",
                "def make():\n    return {'a': 1}\nd = make()\nd['b'] = 2\nd[]",
                5, 2, {'"a"', '"b"'},
            ),
            (
                "bare_nested_subscript_dict_keeps_base_keys_after_subscript_assign",
                "outer = {'x': {'inner': 1}}\nd = outer['x']\nd['b'] = 2\nd[]",
                4, 2, {'"inner"', '"b"'},
            ),
            (
                "bare_dict_comp_keeps_base_keys_after_subscript_assign",
                "d = {'comp': i for i in [1]}\nd['b'] = 2\nd[]",
                3, 2, {'"comp"', '"b"'},
            ),
            (
                "bare_ternary_dict_keeps_base_keys_after_subscript_assign",
                "cond = True\nd = {'a': 1} if cond else {'b': 2}\nd['c'] = 3\nd[]",
                4, 2, {'"a"', '"b"', '"c"'},
            ),
            (
                "nested_if_self_union_keeps_class_attr_with_post_cursor_init_assign",
                "class Test:\n    data = {'from_class': 1}\n    def __init__(self):\n        if True:\n            self.data = self.data | {'beta': 2}\n            self.data[]\n        self.data = {'after': 3}",
                6, 22, {'"from_class"', '"beta"'},
            ),
            (
                "nested_if_aug_union_keeps_class_attr_with_post_cursor_init_assign",
                "class Test:\n    data = {'from_class': 1}\n    def __init__(self):\n        if True:\n            self.data |= {'beta': 2}\n            self.data[]\n        self.data = {'after': 3}",
                6, 22, {'"from_class"', '"beta"'},
            ),
            (
                "fstring_align_equals_format_spec_bracket",
                "config = dict(alpha=1)\nconfig.update({'beta': 2})\ns = f\"{n:=#10x}\" + config['b",
                3, 28, {"'beta'"},
            ),
            (
                "fstring_align_equals_quote_fill_format_spec",
                "config = {'alpha': 1}\ns = f\"{n:='<10}\"; config.get('a",
                2, 31, {"'alpha'"},
            ),
            (
                "self_referencing_attr_rebind_keeps_prior_update",
                "class Test:\n    data = {'base': 1}\nt = Test()\nt.data.update({'added': 2})\nt.data = t.data | {'union': 3}\nt.data[]",
                6, 7, {'"base"', '"added"', '"union"'},
            ),
            (
                "self_referencing_attr_unpack_keeps_prior_subscript",
                "class Test:\n    data = {'base': 1}\nt = Test()\nt.data['added'] = 2\nt.data = {**t.data, 'union': 3}\nt.data[]",
                6, 7, {'"base"', '"added"', '"union"'},
            ),
            (
                "bare_param_default_update_keys",
                "def f(config={'alpha': 1}):\n    config.update({'beta': 2})\n    config[]",
                3, 11, {'"alpha"', '"beta"'},
            ),
            (
                "bare_param_annotated_update_keys",
                "def f(config: dict):\n    config.update({'beta': 2})\n    config[]",
                3, 11, {'"beta"'},
            ),
            (
                "bare_var_update_inside_if_block",
                "config = {'alpha': 1}\nif True:\n    config.update({'beta': 2})\n    config[]",
                4, 11, {'"alpha"', '"beta"'},
            ),
            (
                "bare_var_update_inside_closure",
                "config = {'alpha': 1}\ndef f():\n    config.update({'beta': 2})\n    config[]",
                4, 11, {'"alpha"', '"beta"'},
            ),
            (
                "post_cursor_init_assign_does_not_leak_or_hide_class_and_update",
                "class Test:\n    data = {'from_class': 1}\n    def __init__(self):\n        self.data.update({'added': 2})\n        self.data[]\n        self.data = {'after_cursor': 3}",
                5, 18, {'"from_class"', '"added"'},
            ),
            (
                "post_cursor_init_assign_does_not_leak_after_earlier_assign",
                "class Test:\n    def __init__(self):\n        self.data = {'before': 1}\n        self.data[]\n        self.data = {'after': 2}",
                4, 18, {'"before"'},
            ),
            (
                "update_double_star_mapping_unpacking",
                "other = {'beta': 2}\nconfig = {'alpha': 1}\nconfig.update(**other)\nconfig[]",
                4, 7, {'"alpha"', '"beta"'},
            ),
            (
                "dict_ctor_double_star_mapping_unpacking",
                "other = {'beta': 2}\nconfig = dict(alpha=1, **other)\nconfig |= {'gamma': 3}\nconfig[]",
                4, 7, {'"alpha"', '"beta"', '"gamma"'},
            ),
            (
                "tuple_unpacked_dict_preserved_after_augmented_union",
                "a, b = dict(alpha=1), dict(beta=2)\na |= {'gamma': 3}\na[]",
                3, 2, {'"alpha"', '"gamma"'},
            ),
            (
                "tuple_unpacked_self_attr_union",
                "class T:\n    def __init__(self):\n        self.a, self.b = {'alpha': 1} | {'delta': 4}, {'beta': 2}\n        self.a[]",
                4, 15, {'"alpha"', '"delta"'},
            ),
            (
                "init_self_union_preserves_class_attr",
                "class Test:\n    data = {'alpha': 1}\n    def __init__(self):\n        self.data = self.data | {'beta': 2}\n        self.data[]",
                5, 18, {'"alpha"', '"beta"'},
            ),
            (
                "for_loop_header_resets_outer_attr_mutations",
                "class Test:\n    data = {'base': 1}\nt = Test()\nt.data.update({'stale': 2})\nfor t in [Test()]:\n    t.data[]",
                6, 11, {'"base"'},
            ),
            (
                "with_header_resets_outer_attr_mutations",
                "class Test:\n    data = {'base': 1}\n    def __enter__(self): return self\n    def __exit__(self, *a): pass\nt = Test()\nt.data.update({'stale': 2})\nwith Test() as t:\n    t.data[]",
                8, 11, {'"base"'},
            ),
        )
        for label, text, line, column, expected in rightmost_cases:
            with self.subTest(case=label):
                items = provider.get_completions(
                    text, line, column, namespace={}, static_only=True, fuzzy=False,
                )
                self.assertEqual({item.name for item in items}, expected)

        # Backslash-continued single-line string must not trigger live dict completion.
        ns = {'config': {'alpha': 1, 'beta': 2}}
        self.assertEqual(
            provider.get_completions("s = \"hello \\\nconfig['a", 2, 9, namespace=ns, runtime_only=True, fuzzy=False),
            [],
        )
        live_after_spec = provider.get_completions(
            "s = f\"{n:#x}\" + config['a", 1, 25, namespace=ns, runtime_only=True, fuzzy=False,
        )
        self.assertEqual([(i.name, i.complete) for i in live_after_spec], [("'alpha'", None)])
        live_raw_fstring = provider.get_completions(
            "s = rf\"C:\\{config['a", 1, 20, namespace=ns, runtime_only=True, fuzzy=False,
        )
        self.assertEqual([(i.name, i.complete) for i in live_raw_fstring], [("'alpha'", None)])
        self.assertTrue(provider.is_in_quoted_dict_key("s = rf\"C:\\{config['a", 1, 20))
        live_align_eq = provider.get_completions(
            "s = f\"{n:=#10x}\" + config['b", 1, 28, namespace=ns, runtime_only=True, fuzzy=False,
        )
        self.assertEqual([(i.name, i.complete) for i in live_align_eq], [("'beta'", None)])
        self.assertTrue(provider.is_in_quoted_dict_key("s = f\"{n:=#10x}\" + config['b", 1, 28))

    def test_py37_missing_end_lineno_and_ast_index_fallbacks(self):
        provider = AutocompleteProvider()
        # Simulate Python 3.7 AST node lacking end_lineno/end_col_offset.
        name_node = ast.Name(id='cfg', lineno=1, col_offset=4)
        self.assertEqual(
            provider._ast_node_end_pos((10, 0), ['x = cfg'], name_node),
            (10, 7),
        )
        attr_node = ast.Attribute(value=name_node, attr='data', lineno=1, col_offset=4)
        self.assertIsNone(provider._ast_node_end_pos((10, 0), ['x = cfg.data'], attr_node))

        # Simulate Python 3.7/3.8 ast.Index wrapper on Subscript.slice.
        class _FakeIndex:
            def __init__(self, value):
                self.value = value

        inner = ast.Constant('k')
        with mock.patch.object(ast, 'Index', _FakeIndex, create=True):
            self.assertIs(provider._subscript_slice_node(_FakeIndex(inner)), inner)
            self.assertIs(provider._subscript_slice_node(inner), inner)

    def test_repeated_self_union_does_not_blow_up_exponentially(self):
        provider = AutocompleteProvider()
        lines = [
            "class Test:",
            "    data = {'base': 1}",
            "t = Test()",
            "t.data = {'seed': 1}",
        ]
        lines.extend(["t.data = t.data | t.data"] * 30)
        lines.append("t.data[]")
        code = "\n".join(lines)
        items = provider.get_completions(
            code, len(lines), 7, namespace={}, static_only=True, fuzzy=False,
        )
        self.assertEqual({item.name for item in items}, {'"seed"'})


if __name__ == "__main__":
    unittest.main()
