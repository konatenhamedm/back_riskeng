from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication


class EpochJWTAuthentication(JWTAuthentication):
    """Refuse les jetons dont `epoch` ne correspond plus à `user.session_epoch` (révocation immédiate)."""

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if validated_token.get('epoch', 0) != user.session_epoch:
            raise AuthenticationFailed('Session révoquée.', code='session_revoked')
        return user
