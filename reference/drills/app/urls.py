from django.urls import path

from config.urls import urlpatterns as base

from . import views

urlpatterns = base + [
    path("drill/sleep", views.sleep),
    path("drill/cpu", views.cpu),
    path("drill/crash", views.crash),
    path("drill/sql", views.slow_sql),
    path("drill/hold-tx", views.hold_tx),
    path("drill/touch", views.touch),
    path("drill/echo", views.echo),
]
