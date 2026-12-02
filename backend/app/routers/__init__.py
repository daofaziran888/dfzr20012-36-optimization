"""业务路由汇总：专用资格流程路由在前，通用资源路由在后分派。

main.py 按 ``module.router`` 逐个挂载；risk_flow 含 /api/rule-sources 等固定
单段路径，必须排在 resource 的 /api/{module} 之前，避免被动态模块路由抢先匹配。
"""
from app.routers import risk_flow, resource

ROUTERS = [risk_flow, resource]
