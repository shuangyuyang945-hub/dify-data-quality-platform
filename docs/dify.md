# Dify 编排与导入

目标版本为官方 Dify **1.18.0**，固定官方代码提交 `50abea97062110044f15d0e03ccecadd9ccc87ca`。本仓库的公开工作流使用合成规则，导入后按下文验证。

## 已核对的能力

- User Input 支持自定义文件变量和下拉选择；收集文件不等于解析内容。[官方输入节点说明](https://docs.dify.ai/en/use-dify/nodes/user-input)
- HTTP 节点支持 JSON、文件传递、超时及错误分支。[官方 HTTP 说明](https://docs.dify.ai/en/use-dify/nodes/http-request)
- 固定版本源码中一般文件上传默认15MB，HTTP连接上限默认10秒，读写上限默认600秒；部署配置与具体节点仍可施加更小限制。[版本化配置源码](https://github.com/langgenius/dify/blob/1.18.0/api/configs/feature/__init__.py)
- 本项目不将 ZIP 交给文件抽取器、代码沙盒或模型。独立入口上传完整 ZIP 后取得 input_id；Dify 传该编号。节点读超时20秒，只提交/查询，无需等待后台质检完成。

ZIP 原生上传在目标实例上尚未通过验收；本方案无需依赖它，因此不强行提高 Dify 文件限制。

## 部署

先启动平台并读取专用 Docker 网络子网，再执行：

```powershell
python scripts/prepare_dify.py --platform-cidr <平台专用Docker子网>
docker compose -p spatial-dify --project-directory .local/dify/docker -f .local/dify/docker/docker-compose.yaml -f deploy/dify.override.yaml up -d nginx worker worker_beat sandbox ssrf_proxy plugin_daemon
```

入口默认为 `http://localhost:18081`。脚本在忽略目录下载官方固定版本，生成随机内部凭据，仅对平台专用子网设置 SSRF 私网访问白名单；不要关闭 SSRF 防护或放开所有私有地址。Dify SSRF proxy 连接平台网络，服务地址为 `http://quality-api:8000`。

Dify 不使用知识库/模型时无需为了展示技术栈额外构建向量检索。固定官方版本仍包含部分基础依赖；镜像拉取失败时先修复可信镜像源/代理，不使用来源不明镜像替代。

覆盖配置移除本阶段不使用的插件调试端口映射，避免上游默认配置监听所有网卡；正常插件接口仍通过容器网络访问。该配置使用 Compose 的 `!override` 标签，需 Compose 2.24.4+；本机实际使用5.5.1。更改端口后须通过实际容器映射核验，不能只检查配置文件。

## 导入

1. 在 Dify 创建管理员及工作区，导入 `dify/submit.yml`、`dify/query.yml`。
2. 每个应用配置环境变量 API_BASE 为 `http://quality-api:8000`，将 API_TOKEN 设置为 secret，值取平台本地 API_KEY。仓库 DSL 中令牌为空。
3. 提交工作流选择农业区、输入图层及接入方式。ZIP 模式先在平台上传，复制输入编号；共享模式填写根目录编号与相对路径，工作流登记后再提交。
4. 结果为 job_id 和 queued 状态。复制编号到查询工作流，running/queued/retrying 时稍后再次运行查询。
5. succeeded 时返回短期下载链接；failed 时返回安全错误码、尝试次数和耗时。网络或输入校验失败进入错误分支。
6. 发布并分别执行成功、区域不匹配、图层不存在、HTTP无法连接场景，记录实际运行日志；导出前确认令牌已移除。不要将带密钥的 DSL 提交 Git。

本机专用实例可运行 `python scripts/bootstrap_dify.py` 自动初始化、导入和发布；管理员凭据仅保存在Git忽略的 `.local/dify-admin.json`，不在控制台打印。脚本拒绝覆盖其他已初始化且无本地所有者凭据的实例，不重复创建已导入应用。

先通过平台合成测试，再运行 `python scripts/dify_smoke.py`，复现实际Dify提交、查询下载及代码节点错误分支；结果记录于 `.local/dify-evidence.json`。调试接口使用SSE，客户端在 `workflow_finished` 事件结束读取，不等待连接关闭。

部署覆盖配置让Worker在API健康后启动，由API统一完成数据库迁移；Go插件日志级别使用WARN，Celery使用WARNING，不能把同一个枚举值强行传给两者。更换Redis密码必须同步CELERY_BROKER_URL。重建Dify API后需核对入口状态，必要时重启其官方Nginx容器。

`scripts/build_dsl.py` 可重复生成公开 DSL。代码节点仅校验 UUID/字段和序列化 JSON；不做隶属度、指数、等级或汇总计算。

## 可选自然语言摘要

默认关闭 LLM，当前不要求模型凭据。以后启用时，只向摘要节点传 `summary.counts` 等经确认的汇总结果，不传图斑、路径或原始属性。建议提示：

> 仅解释输入的结构化计数，按问题类型提出整改顺序。不得新增、修改、推算、补算任何数值。不能确定时明确说明。数值结论以确定性检查JSON和Excel为准。

模型文本应作为独立说明，不写回任务事实表或覆盖报告。尚未实际调用的模型与摘要能力不列为已验证。
