"""Every analysis option is described and titled for the surfaces generated from it (chat tools, editor forms)."""

from latris.schema.build_spec import ANALYSIS_MODELS, ANALYSIS_OPTIONS

OPTIONS = {n for m in ANALYSIS_MODELS for n in m.model_fields if n != "kind"}
INPUT_KINDS = {
    "clock", "assignments", "scenarios", "scenario", "arm", "factors", "factor", "state", "factor-states",
    "factor-weights", "factor-values", "dataset", "column", "values", "column-map", "metric",
}


def test_every_option_is_described_and_titled():
    assert sorted(OPTIONS - set(ANALYSIS_OPTIONS)) == []
    assert all(o.title and o.doc for o in ANALYSIS_OPTIONS.values())


def test_the_table_names_only_options_that_exist_and_known_inputs():
    assert sorted(set(ANALYSIS_OPTIONS) - OPTIONS) == []  # an option no analysis takes any more
    assert {o.input for o in ANALYSIS_OPTIONS.values() if o.input} <= INPUT_KINDS  # a surface must know each one



def test_schemas_carry_title_description_and_input():
    for m in ANALYSIS_MODELS:
        for name, prop in m.model_json_schema()["properties"].items():
            if name == "kind":
                continue
            option = ANALYSIS_OPTIONS[name]
            assert prop["title"] == option.title and prop["description"]
            assert prop.get("x-input") == option.input
