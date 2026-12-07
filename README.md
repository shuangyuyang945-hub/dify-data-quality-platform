# 基于 Dify 的数据质检与自动化交付平台

把耕地质量评价中的人工核验和本地脚本封装成可通过浏览器操作的服务。Dify 编排任务提交与查询，Python 按既定规则核对输入字段、计算结果和最终等级，后台任务生成 JSON 和 Excel 成果。

```mermaid
flowchart LR
    A[ZIP 上传或共享目录] --> B[Dify 提交工作流]
    B --> C[FastAPI 任务接口]
    C --> D[Celery 后台规则核验]
    D --> E[JSON 和 Excel]
    F[Dify 查询工作流] --> C
    C --> G[任务状态和下载链接]
```

ZIP 在平台上传后取得输入编号。共享目录方式由 Dify 登记服务器上的相对路径。两种方式都返回任务编号，可以稍后查询状态、下载成果。

## 本机运行

安装 Python 3.12、Docker 和 Docker Compose，使用 Linux 容器。初始化会生成本机配置和随机凭据。

```powershell
python scripts/init_env.py
docker compose up -d --build
```

打开 [平台首页](http://127.0.0.1:18080/)，在页面输入本机 `.env` 中的 `API_KEY`。首次构建需要访问基础镜像仓库、依赖仓库和 MinIO 源码。

在另一个终端安装测试依赖并运行合成样本。

```powershell
python -m pip install -e ".[test]"
python -m scripts.smoke --base-url http://127.0.0.1:18080
```

脚本生成两类标记明确的合成 FileGDB 数据，各走 ZIP 和共享目录两条路径，核对 JSON 与直接运行内核的结果及下载文件摘要。生成文件和任务记录留在本机。

## 导入 Dify

按 [Dify 部署与导入](docs/dify.md) 启动 Dify 1.18.0，导入 `dify/submit.yml` 和 `dify/query.yml`。设置工作流的 `API_BASE` 和 `API_TOKEN`，用合成样本运行一次提交和查询。

## 验证范围

公开版使用合成数据、规则参数和地区标签，演示任务编排、校验和文件交付。自动化测试覆盖两套合成规则、FileGDB 读取、后台任务和 JSON／Excel 导出。运行主线质检无需模型密钥。

后端和规则位于 `quality_platform/`，异步报表位于 `report/`，部署配置位于 `deploy/`，合成样本验证与自动化测试分别位于 `scripts/` 和 `tests/`。详细数据流见 [架构说明](docs/architecture.md)。
