from django.contrib import admin
from django.urls import include, path

from admin_api_mcp import AdminApiSite
from admin_api_mcp.mcp import AdminMcpSite
from admin_api_mcp.mcp.sites import DEFAULT_INSTRUCTIONS

# Branding lives in settings.UNFOLD (SITE_TITLE / SITE_HEADER) and
# templates/admin/base_site.html.
# REST lives under /api/v1/ (api_site adds its own v1/ prefix); core.urls' /api/records/
# does not overlap with it. MCP Streamable HTTP lives at /mcp/ (and /mcp via middleware).
AGROTRACE_MCP_INSTRUCTIONS = (
    "\n\nAgroTrace kuralları: Kullanıcıyla her zaman Türkçe konuş. "
    "Alan birimi dekardır; `da` birim kodu dekar anlamına gelir. "
    "Ürün ve girdi adları ilk harfleri büyük yazılır (Nohut, Buğday, Tohum). "
    "Yazma işlemlerinde önce dry_run=true çalıştır, sonra aynı veriyi confirm_token ile kaydet. "
    "Parsel, blok ve norm kayıtlarında sahip (user) alanını gönderme; token kullanıcısına otomatik bağlanır."
)

api_site = AdminApiSite(admin_site=admin.site, require_dry_run=True)
mcp_site = AdminMcpSite(
    api_site,
    instructions=DEFAULT_INSTRUCTIONS + AGROTRACE_MCP_INSTRUCTIONS,
)

# Named lookup instead of positional [0] so future extra routes in the package cannot shift it.
mcp_endpoint_view = next(p.callback for p in mcp_site.get_urls() if p.name == "endpoint")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("mcp/", mcp_site.urls),
    # POST /mcp without trailing slash must not 301-redirect and drop the body.
    path("mcp", mcp_endpoint_view),
    path("api/", api_site.urls),
    path("", include("core.urls")),
]
