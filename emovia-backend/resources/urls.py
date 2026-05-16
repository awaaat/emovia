# resources/urls.py
from django.urls import path
from .views.views import (   # changed from .views to .views.views
    CategoryViewSet,
    ResourceViewSet,
    CollectionViewSet,
    CrisisHotlineViewSet,
    ResourceDashboardView,
)

app_name = "resources"

# Convert ViewSet actions to explicit paths
urlpatterns = [
    # Categories (read-only for users, admin actions separate)
    path("categories/", CategoryViewSet.as_view({"get": "list"}), name="category-list"),
    path("categories/<slug:slug>/", CategoryViewSet.as_view({"get": "retrieve"}), name="category-detail"),

    # Admin category management
    path("admin/categories/", CategoryViewSet.as_view({"post": "create"}), name="admin-category-create"),
    path("admin/categories/<slug:slug>/", CategoryViewSet.as_view({"patch": "partial_update", "delete": "destroy"}), name="admin-category-detail"),

    # Resources (user endpoints)
    path("", ResourceViewSet.as_view({"get": "list"}), name="resource-list"),
    path("<slug:slug>/", ResourceViewSet.as_view({"get": "retrieve"}), name="resource-detail"),
    path("<slug:slug>/view/", ResourceViewSet.as_view({"post": "log_view"}), name="resource-view"),
    path("<slug:slug>/progress/", ResourceViewSet.as_view({"post": "update_progress"}), name="resource-progress"),
    path("<slug:slug>/bookmark/", ResourceViewSet.as_view({"post": "toggle_bookmark"}), name="resource-bookmark"),
    path("<slug:slug>/feedback/", ResourceViewSet.as_view({"post": "submit_feedback"}), name="resource-feedback"),

    # User personal resources
    path("my/progress/", ResourceViewSet.as_view({"get": "my_progress"}), name="my-progress"),
    path("my/bookmarks/", ResourceViewSet.as_view({"get": "my_bookmarks"}), name="my-bookmarks"),

    # Crisis resources + hotlines
    path("crisis/", ResourceViewSet.as_view({"get": "crisis"}), name="crisis-resources"),

    # Admin resource management
    path("admin/resources/", ResourceViewSet.as_view({"post": "create"}), name="admin-resource-create"),
    path("admin/resources/<slug:slug>/", ResourceViewSet.as_view({"patch": "partial_update", "delete": "destroy"}), name="admin-resource-detail"),
    path("admin/resources/<slug:slug>/publish/", ResourceViewSet.as_view({"post": "publish"}), name="admin-resource-publish"),
    path("admin/resources/<slug:slug>/unpublish/", ResourceViewSet.as_view({"post": "unpublish"}), name="admin-resource-unpublish"),

    # Collections (admin)
    path("admin/collections/", CollectionViewSet.as_view({"get": "list", "post": "create"}), name="collection-list"),
    path("admin/collections/<slug:slug>/", CollectionViewSet.as_view({"get": "retrieve", "patch": "partial_update", "delete": "destroy"}), name="collection-detail"),
    path("admin/collections/<slug:slug>/add/", CollectionViewSet.as_view({"post": "add_resource"}), name="collection-add"),
    path("admin/collections/<slug:slug>/remove/", CollectionViewSet.as_view({"post": "remove_resource"}), name="collection-remove"),

    # Crisis Hotlines (admin)
    path("admin/hotlines/", CrisisHotlineViewSet.as_view({"get": "list", "post": "create"}), name="hotline-list"),
    path("admin/hotlines/<uuid:id>/", CrisisHotlineViewSet.as_view({"get": "retrieve", "patch": "partial_update", "delete": "destroy"}), name="hotline-detail"),

    # Admin dashboard
    path("admin/dashboard/", ResourceDashboardView.as_view(), name="admin-dashboard"),
]