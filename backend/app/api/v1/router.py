"""Version 1 API router."""

from fastapi import APIRouter

from app.api.v1 import (
    ai_settings,
    anomalies,
    assistant,
    audit,
    auth,
    backups,
    categories,
    dashboard,
    finance,
    forecasts,
    invoices,
    media,
    my_ai,
    notifications,
    payments,
    products,
    purchasing,
    reports,
    roles,
    sales,
    stock,
    suppliers,
    users,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(ai_settings.router)
api_router.include_router(my_ai.router)
api_router.include_router(users.router)
api_router.include_router(roles.router)
api_router.include_router(audit.router)
api_router.include_router(categories.router)
api_router.include_router(products.router)
api_router.include_router(suppliers.router)
api_router.include_router(stock.router)
api_router.include_router(sales.router)
api_router.include_router(payments.router)
api_router.include_router(purchasing.router)
api_router.include_router(finance.router)
api_router.include_router(invoices.router)
api_router.include_router(dashboard.router)
api_router.include_router(forecasts.router)
api_router.include_router(anomalies.router)
api_router.include_router(notifications.router)
api_router.include_router(reports.router)
api_router.include_router(backups.router)
api_router.include_router(media.router)
api_router.include_router(assistant.router)
