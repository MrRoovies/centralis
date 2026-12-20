
from django.urls import path
from .webhooks.goto_webhook import webhook_goto
from . import views

urlpatterns = [
    path('', views.login_template, name="login_template"),
    path('login', views.login_view, name="login"),
    path('logout', views.logout_view, name="logout"),
    path('home', views.home, name="home"),

    # urls.py
    path("api/ws-token/", views.ws_token, name="ws_token"),
    path("webhooks/goto/<str:segredo>/", webhook_goto, name="webhook_goto"),
]