"""Generate reviewable Dify DSL; code nodes serialize/validate JSON only."""
import copy
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def variable(key, label, kind="text-input", required=True, options=None, default=None):
    result = dict(variable=key, label=label, type=kind, required=required, max_length=512, options=options or [])
    if default is not None:
        result["default"] = default
    return result


class Graph:
    def __init__(self, name):
        self.name, self.nodes, self.edges = name, [], []

    def node(self, key, kind, title, **data):
        x, y = 50 + (len(self.nodes) % 5) * 320, 60 + (len(self.nodes) // 5) * 250
        self.nodes.append(dict(id=key, type="custom", position=dict(x=x, y=y), positionAbsolute=dict(x=x, y=y),
            width=244, height=100, selected=False, sourcePosition="right", targetPosition="left",
            data=dict(type=kind, title=title, desc="", selected=False, **data)))
        return key

    def edge(self, source, target, handle="source"):
        types = {n["id"]: n["data"]["type"] for n in self.nodes}
        self.edges.append(dict(id=f"{source}-{handle}-{target}", source=source, target=target,
            sourceHandle=handle, targetHandle="target", type="custom", zIndex=0,
            data=dict(sourceType=types[source], targetType=types[target], isInIteration=False, isInLoop=False)))

    def http(self, key, title, method, route, body=None):
        return self.node(key, "http-request", title, method=method, url="{{#env.API_BASE#}}" + route,
            authorization={"type": "no-auth"}, headers="Authorization:Bearer {{#env.API_TOKEN#}}\nContent-Type:application/json",
            params="", body={"type": "json", "data": [{"id": "body", "key": "", "type": "text", "value": body}]} if body else {"type": "none", "data": []},
            timeout=dict(connect=5, read=20, write=20), ssl_verify=True,
            retry_config=dict(enabled=False, max_retries=0, retry_interval=1000), **{"error_strategy": "fail-branch"})

    def code(self, key, title, code, variables, outputs):
        return self.node(key, "code", title, code_language="python3", code=code,
            variables=[dict(variable=name, value_selector=selector) for name, selector in variables.items()],
            outputs={name: dict(type=kind, children=None) for name, kind in outputs.items()},
            **{"error_strategy": "fail-branch"})

    def condition(self, key, title, selector, value, op="is", vartype="string"):
        return self.node(key, "if-else", title, cases=[dict(id="true", case_id="true", logical_operator="and",
            conditions=[dict(id=f"{key}-condition", variable_selector=selector, comparison_operator=op,
                            value=value, varType=vartype)])])

    def end(self, key, selector, name="result", kind="string"):
        return self.node(key, "end", "结果", outputs=[dict(variable=name, value_selector=selector, value_type=kind)])

    def finish(self, filename):
        error_template = self.node("failure", "template-transform", "请求失败说明", template="请求失败。请检查输入编号、农业区、图层及服务状态；失败任务可在平台查询原因并重试。", variables=[])
        self.end("failure_end", ["failure", "output"])
        self.edge("failure", "failure_end")
        for n in self.nodes[:]:
            if n["data"].get("error_strategy") == "fail-branch":
                self.edge(n["id"], error_template, "fail-branch")
        doc = dict(kind="app", version="0.7.0", dependencies=[], app=dict(name=self.name,
            description="确定性检查服务编排；ZIP 在独立平台上传，Dify 仅接收输入编号。", mode="workflow", icon="🌱", icon_background="#D5F5E3", use_icon_as_answer_icon=False),
            workflow=dict(conversation_variables=[], environment_variables=[
                dict(id="fd327319-5378-4a19-9bae-cf41060994b2", name="API_BASE", value="http://quality-api:8000", value_type="string", selector=["env", "API_BASE"]),
                dict(id="b42b1e9b-1da8-4708-b303-9ba990ebfcd9", name="API_TOKEN", value="", value_type="secret", selector=["env", "API_TOKEN"])],
                features=dict(file_upload=dict(enabled=False), opening_statement="", retriever_resource=dict(enabled=False),
                    sensitive_word_avoidance=dict(enabled=False), speech_to_text=dict(enabled=False), suggested_questions=[],
                    suggested_questions_after_answer=dict(enabled=False), text_to_speech=dict(enabled=False)),
                graph=dict(nodes=self.nodes, edges=self.edges, viewport=dict(x=0, y=0, zoom=.7))))
        folder = ROOT / "dify"
        folder.mkdir(exist_ok=True)
        (folder / filename).write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")


def submit():
    g = Graph("耕地质量检查—提交任务")
    g.node("start", "start", "检查输入", variables=[
        variable("region", "农业区", "select", options=["合成规则 A", "合成规则 B"]),
        variable("layer", "输入图层", default="units"),
        variable("mode", "接入方式", "select", options=["上传ZIP后取得的输入编号", "共享目录"]),
        variable("input_id", "已上传输入编号", required=False), variable("root_id", "共享根目录编号", required=False, default="default"),
        variable("relative_path", "GDB相对路径", required=False)])
    g.condition("mode", "选择数据接入", ["start", "mode"], "共享目录")
    g.edge("start", "mode")
    g.code("shared_json", "校验共享输入", '''import json
def main(root_id, relative_path):
    if not root_id or not relative_path:
        raise ValueError("SHARED_INPUT_REQUIRED")
    return {"body": json.dumps({"root_id": root_id, "relative_path": relative_path})}
''', {k: ["start", k] for k in ["root_id", "relative_path"]}, {"body": "string"})
    g.edge("mode", "shared_json", "true")
    g.http("shared", "登记共享输入", "post", "/inputs/shared", "{{#shared_json.body#}}")
    g.edge("shared_json", "shared")
    g.code("shared_id", "读取登记编号", '''import json
def main(body):
    return {"input_id": json.loads(body)["input_id"]}
''', {"body": ["shared", "body"]}, {"input_id": "string"})
    g.edge("shared", "shared_id")
    for branch, source in [("zip", ["start", "input_id"]), ("shared", ["shared_id", "input_id"])]:
        key = branch + "_job_json"
        g.code(key, "校验并组装提交请求", '''import json
import uuid
def main(input_id, region, layer):
    regions = {"合成规则 A": "demo_a", "合成规则 B": "demo_b"}
    if not layer or region not in regions:
        raise ValueError("INVALID_JOB_INPUT")
    return {"body": json.dumps({"input_id": str(uuid.UUID(input_id)), "region": regions[region], "layer": layer})}
''', {"input_id": source, "region": ["start", "region"], "layer": ["start", "layer"]}, {"body": "string"})
        g.edge("mode" if branch == "zip" else "shared_id", key, "false" if branch == "zip" else "source")
        g.http(branch + "_submit", "提交异步任务", "post", "/jobs", "{{#" + key + ".body#}}")
        g.edge(key, branch + "_submit")
        g.end(branch + "_end", [branch + "_submit", "body"], "task")
        g.edge(branch + "_submit", branch + "_end")
    g.finish("submit.yml")


def query():
    g = Graph("耕地质量检查—查询与下载")
    g.node("start", "start", "任务编号", variables=[variable("job_id", "任务编号")])
    g.code("validated", "校验任务编号", '''import uuid
def main(job_id):
    return {"job_id": str(uuid.UUID(job_id))}
''', {"job_id": ["start", "job_id"]}, {"job_id": "string"})
    g.edge("start", "validated")
    g.http("status", "读取持久任务状态", "get", "/jobs/{{#validated.job_id#}}")
    g.edge("validated", "status")
    g.code("parsed", "读取结构化状态", '''import json
def main(body):
    data = json.loads(body)
    return {"status": data.get("status", "failed"), "result": data}
''', {"body": ["status", "body"]}, {"status": "string", "result": "object"})
    g.edge("status", "parsed")
    g.condition("done", "任务是否完成", ["parsed", "status"], "succeeded")
    g.edge("parsed", "done")
    g.http("results", "获取短期签名下载链接", "get", "/jobs/{{#validated.job_id#}}/results")
    g.edge("done", "results", "true")
    g.end("download", ["results", "body"], "download_links")
    g.edge("results", "download")
    g.end("pending", ["parsed", "result"], "task", "object")
    g.edge("done", "pending", "false")
    g.finish("query.yml")


if __name__ == "__main__":
    submit()
    query()
    print("Generated two workflows with no data, credentials or calculation nodes.")
