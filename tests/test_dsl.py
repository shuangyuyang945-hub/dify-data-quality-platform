import json
from pathlib import Path
from uuid import uuid4

import pytest
import yaml

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize("name", ["submit", "query"])
def test_dsl_graph_and_secrets(name):
    doc = yaml.safe_load((ROOT / "dify" / f"{name}.yml").read_text(encoding="utf-8"))
    workflow = doc["workflow"]
    assert not workflow["features"]["file_upload"]["enabled"]
    assert next(x for x in workflow["environment_variables"] if x["name"] == "API_TOKEN")["value"] == ""
    graph = workflow["graph"]
    nodes = {node["id"]: node["data"] for node in graph["nodes"]}
    for edge in graph["edges"]:
        assert edge["source"] in nodes and edge["target"] in nodes
    assert sum(n["type"] == "start" for n in nodes.values()) == 1
    for key, node in nodes.items():
        if node.get("error_strategy") == "fail-branch":
            assert any(e["source"] == key and e["sourceHandle"] == "fail-branch" for e in graph["edges"])
        if node["type"] == "http-request":
            assert node["timeout"]["read"] == 20
            assert not node["retry_config"]["enabled"]
    assert not any(node["type"] == "llm" for node in nodes.values())


def test_submission_json_nodes_validate_and_preserve_literal_strings():
    doc = yaml.safe_load((ROOT / "dify/submit.yml").read_text(encoding="utf-8"))
    nodes = {x["id"]: x["data"] for x in doc["workflow"]["graph"]["nodes"]}
    namespace = {}
    exec(nodes["zip_job_json"]["code"], namespace)
    source_id = str(uuid4())
    layer = 'a"},"region":"demo_b'
    result = namespace["main"](source_id, "合成规则 A", layer)
    assert json.loads(result["body"]) == {"input_id": source_id, "region": "demo_a", "layer": layer}
    with pytest.raises(ValueError):
        namespace["main"]("bad", "合成规则 A", "units")
