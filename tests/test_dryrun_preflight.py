import pytest

from slime_automation.engine.dryrun import DryRunError, prepare_dry_run
from slime_automation.engine.models import Workflow
from slime_automation.storage.templates import Template


def workflow(data):
    return Workflow.model_validate({"id": "root", "name": "Root", "steps": data})


def test_preflight_resolves_nested_templates_and_rejects_missing(tmp_path):
    root = workflow(
        [
            {
                "id": "c",
                "action": "condition",
                "template": "home",
                "then": [{"id": "d", "action": "detect", "template": "detail"}],
            }
        ]
    )
    home = Template("1", "home", "", 0.8, tmp_path / "home.png")
    detail = Template("2", "detail", "", 0.8, tmp_path / "detail.png")
    home.path.write_bytes(b"home")
    detail.path.write_bytes(b"detail")
    with pytest.raises(DryRunError, match="detail"):
        prepare_dry_run(root, {}, [home])
    paths, children = prepare_dry_run(root, {}, [home, detail])
    assert paths == {"home": home.path, "detail": detail.path}
    assert children == {}


def test_preflight_rejects_duplicate_template_names_and_recursive_reference(tmp_path):
    root = workflow([{"id": "d", "action": "detect", "template": "home"}])
    duplicate = [
        Template("1", "home", "", 0.8, tmp_path / "a"),
        Template("2", "HOME", "", 0.8, tmp_path / "b"),
    ]
    with pytest.raises(DryRunError, match="Multiple"):
        prepare_dry_run(root, {}, duplicate)
    loop = workflow([{"id": "sub", "action": "run_workflow", "workflow": "root"}])
    with pytest.raises(DryRunError, match="Recursive"):
        prepare_dry_run(loop, {"root": loop}, [])
