"""Generated code must share a defined input API with the trusted runner."""

import ast
from pathlib import Path

import pytest

from yanji import adaptive


@pytest.mark.parametrize("name", ["input_namespaces", "tables", "results"])
def test_supported_input_names_are_visible_inside_functions(name):
    code = f"def main():\n    value = {name}\n    return value\nmain()"
    assert adaptive.validate_code(code) == code


@pytest.mark.parametrize("name", ["runtime_context", "dataset", "input_schema"])
def test_unknown_globals_are_rejected_before_execution(name):
    with pytest.raises(adaptive.ProgramFailure, match=name):
        adaptive.validate_code(f'def main():\n    return {name}["tables"]\nmain()')


def test_imports_closures_and_main_guard_are_valid():
    code = """from scipy import stats

def main():
    frame = next(iter(tables.values()))
    factor = len(frame)
    def score(values):
        return stats.rankdata(values) / factor
    return [score(frame[column]) for column in frame.columns]

if __name__ == '__main__':
    main()
"""
    assert adaptive.validate_code(code) == code


def test_runner_matches_declared_api_and_aliases_reference_real_inputs():
    tree = ast.parse(Path(adaptive.__file__).with_name("program_runner.py").read_text())
    namespace = next(
        node.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "namespace" for t in node.targets)
    )
    entries = {key.value: value for key, value in zip(namespace.keys, namespace.values)}
    assert set(entries) == adaptive.RUNTIME_GLOBALS
    aliases = entries["input_namespaces"]
    assert {key.value: value.id for key, value in zip(aliases.keys, aliases.values)} == {
        "tables": "tables",
        "results": "results",
    }
    assert entries["__name__"].value == "__main__"


def test_custom_pathway_inputs_exclude_placeholder_rows_without_changing_source():
    import pandas as pd

    source = pd.DataFrame(
        {"S1": [100, 50, 40, 3, 2]},
        index=["UNINTEGRATED|s__X", "UNMAPPED", "READS_UNMAPPED", "PWY1|s__X", "PWY2|s__Y"],
    )
    original = source.copy(deep=True)
    frame, audit = adaptive.analysis_input_frame(
        {"id": "d1", "filename": "pathways.tsv", "data_type": "functional"}, source
    )
    assert frame.index.tolist() == ["PWY1|s__X", "PWY2|s__Y"]
    assert frame.S1.nlargest(1).index.tolist() == ["PWY1|s__X"]
    assert audit["excluded_special_rows"] == 3
    pd.testing.assert_frame_equal(source, original)


def test_metadata_values_are_not_filtered_as_pathway_placeholders():
    import pandas as pd

    source = pd.DataFrame({"group": ["A"]}, index=["UNMAPPED"])
    frame, audit = adaptive.analysis_input_frame(
        {"id": "d1", "filename": "metadata.tsv", "data_type": "metadata"}, source
    )
    assert frame is source and audit is None


def test_placeholder_only_pathway_matrix_is_not_a_successful_analysis():
    import pandas as pd

    with pytest.raises(adaptive.ProgramFailure, match="没有可分析的真实通路"):
        adaptive.analysis_input_frame(
            {"id": "d1", "filename": "pathways.tsv", "data_type": "functional"},
            pd.DataFrame({"S1": [1]}, index=["UNMAPPED"]),
        )


def output_program(code):
    from yanji.contracts import AnalysisProgram

    return AnalysisProgram(
        method="输出关联结果表",
        inputs=["d1"],
        requirements=[{"id": "r1", "description": "核对结果"}],
        outputs=[{"name": "associations", "kind": "table", "title": "关联"}],
        code=code,
    )


@pytest.mark.parametrize(
    "call",
    [
        "emit_chart(plt.figure(), 'top_heatmap')",
        "emit_chart(plt.figure(), name='associations')",
        "emit_table(pd.DataFrame(), 'extra')",
    ],
)
def test_undeclared_outputs_rejected_before_execution(call):
    with pytest.raises(adaptive.ProgramFailure, match="输出未遵守确认方案") as exc:
        adaptive.validate_output_access(output_program(call))
    assert exc.value.diagnostic["allowed_outputs"] == {"associations": "table"}


def test_output_validation_allows_declared_and_computed_names():
    adaptive.validate_output_access(
        output_program("emit_table(pd.DataFrame(), name='associations')")
    )
    adaptive.validate_output_access(
        output_program("name = 'associations'\nemit_table(pd.DataFrame(), name)")
    )


def test_generation_corrects_extra_chart_against_frozen_outputs(monkeypatch):
    from yanji import agent

    calls = []

    def model(messages, **kwargs):
        calls.append(list(messages))
        if len(calls) == 1:
            return {"code": "emit_chart(plt.figure(), 'top_heatmap')"}
        assert "输出未遵守确认方案" in messages[-1]["content"]
        return {"code": "emit_table(pd.DataFrame(), 'associations')"}

    monkeypatch.setattr(agent, "model_json", model)
    monkeypatch.setattr(adaptive, "schema_context", lambda _: [])
    monkeypatch.setattr(adaptive, "align_datasets", lambda _: [])
    monkeypatch.setattr(adaptive, "available", lambda: True)
    p = output_program("")
    result = adaptive.generate(p, [{"id": "d1"}], "关联分析")
    assert len(calls) == 2
    assert result.outputs == p.outputs
    assert "emit_chart" not in result.code
