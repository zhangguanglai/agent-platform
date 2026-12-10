ARG BASE=higress-registry.cn-hangzhou.cr.aliyuncs.com/agentteams/agentteams-harness-deepseek:v1.2.9
FROM ${BASE}
COPY matrix_bridge.py /opt/agentteams/scripts/matrix_bridge.py
COPY index.js /opt/agentteams/dsh/node_modules/@deepseek-ai/dsh-system-prompt/lib/index.js
RUN chmod 0755 /opt/agentteams/scripts/matrix_bridge.py \
    && node --check /opt/agentteams/dsh/node_modules/@deepseek-ai/dsh-system-prompt/lib/index.js \
    && python3 -c "import ast; ast.parse(open('/opt/agentteams/scripts/matrix_bridge.py', encoding='utf-8').read())"
