# 构建范围是仓库根目录（docker-compose.yml 里 context: .），这样 agents/ 的 md 能打进镜像：
# 镜像 = 某个版本的代码 + 同一版本的 Agent md，可追溯。根目录的 .dockerignore 限定只带入需要的文件。
# 基础镜像固定 Debian 13（trixie），不随 slim 默认标签漂移（#1388，docs/安全扫描.md「暂无修复版本的处理」）
FROM python:3.12-slim-trixie
# 打上基础镜像发布后的系统安全更新（trivy 扫描，docs/安全扫描.md）
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
# 四期 A50：扫描件、图片本地离线文字识别。Tesseract（Apache-2.0）+ poppler-utils 的 pdftoppm（GPL，独立命令行调用）；
# 版本随基础镜像的 Debian 稳定版源（发行版内只做安全更新），实际版本由测试机构建后记入 PR，语言包覆盖国内与海外首批地区；运行期不联网。镜像约增 120MB。
RUN apt-get update && apt-get install -y --no-install-recommends \
      tesseract-ocr poppler-utils \
      tesseract-ocr-chi-sim tesseract-ocr-chi-tra tesseract-ocr-eng tesseract-ocr-fra tesseract-ocr-por \
      tesseract-ocr-tha tesseract-ocr-vie tesseract-ocr-ind tesseract-ocr-msa \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv
COPY backend/requirements.txt .
# 国内网络可在构建时传入镜像源：--build-arg PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/
ARG PIP_INDEX_URL=https://pypi.org/simple
# 基础镜像自带 pip 25.0.1 有 CVE-2025-8869 等（#1418），先升到固定版本再装依赖
RUN pip install -i ${PIP_INDEX_URL} pip==25.3 && pip install -i ${PIP_INDEX_URL} -r requirements.txt

COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/alembic_kb ./alembic_kb
COPY backend/app ./app
# Agent md：运行时从 /srv/agents 读取（测试机可用只读挂载覆盖，改 md 不用重建镜像）
COPY agents ./agents
# 服务产品与模块配置（二期 A1，docs/接口约定.md），与 md 一样可只读挂载覆盖
COPY products ./products
COPY modules ./modules
COPY industries ./industries
# 知识条目文件、评测题（命令行 kb-import / kb-eval 用，如 /srv/knowledge/samples）
COPY knowledge ./knowledge
# 使用者指导书（六期 A86 顾问对话“平台帮助”检索用；运维、部署手册不打进镜像）
COPY docs/*指导书*.md ./help/
COPY docs/作业指导书/作业指导书.md ./help/
# 六期 G12（BS28）版本自证：构建时传 --build-arg GIT_SHA=$(git rev-parse --short HEAD)（compose 读 .env 或环境变量 GIT_SHA），
# 写入 /srv/VERSION（提交号、构建时间），GET /api/version 返回；放在最后，只有这一层随提交号重建
ARG GIT_SHA=unknown
RUN printf '%s\n%s\n' "${GIT_SHA}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > /srv/VERSION
# 代码和 md 归 root 所有，应用用户只读
RUN useradd -r -u 10001 app
USER app

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=4).status==200 else 1)"
# 先单进程做一次启动初始化（迁移、初始账号等），再起 uvicorn 多 worker，worker 不再各自初始化（G11 #1423、#1450）
CMD ["sh", "-c", "python -m app.startup && APP_INIT_DONE=1 exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
