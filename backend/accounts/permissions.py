from rest_framework.permissions import BasePermission

from .models import User


class _RolePermission(BasePermission):
    roles: tuple = ()

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role in self.roles)


class IsAdmin(_RolePermission):
    roles = (User.Role.ADMIN,)


class IsSupervisor(_RolePermission):
    roles = (User.Role.SUPERVISOR,)


class IsAdminOrSupervisor(_RolePermission):
    roles = (User.Role.ADMIN, User.Role.SUPERVISOR)


class IsEmployee(_RolePermission):
    roles = (User.Role.EMPLOYEE,)


class IsEmployeeOrAdmin(_RolePermission):
    """Employee pages; admins open them in preview mode (nothing is saved)."""

    roles = (User.Role.EMPLOYEE, User.Role.ADMIN)
