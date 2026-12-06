# 打补丁的 DSH Worker 镜像（L2，见 docs/adr/0002 与 patches/README.md）
#
# 只在补丁未上游化时使用。构建入口是 scripts/build_patched_image.py：
# 它从 BASE 镜像里取出原始文件、应用 patches/0001-*.patch、做语法校验，
# 再把结果作为构建上下文的一部分交给这里，避免把上游源码整份复制进仓库。
ARG BASE=higress-registry.cn-hangzhou.cr.aliyuncs.com/agentteams/agentteams-harness-deepseek:v1.2.9
FROM ${BASE}

COPY matrix_bridge.py /opt/agentteams/scripts/matrix_bridge.py
RUN chmod 0755 /opt/agentteams/scripts/matrix_bridge.py \
    && python3 -c "import ast; ast.parse(open('/opt/agentteams/scripts/matrix_bridge.py', encoding='utf-8').read())"
