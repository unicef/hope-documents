from unittest.mock import MagicMock, patch

from django.conf import settings
from django.test import override_settings

from hope_documents.modules.social.pipeline import save_to_group


def test_pipeline_contains_associate_by_email():
    pipeline = settings.SOCIAL_AUTH_PIPELINE
    assert "social_core.pipeline.social_auth.associate_by_email" in pipeline
    idx_assoc_by_email = pipeline.index("social_core.pipeline.social_auth.associate_by_email")
    idx_get_username = pipeline.index("social_core.pipeline.user.get_username")
    idx_associate_user = pipeline.index("social_core.pipeline.social_auth.associate_user")
    assert idx_get_username < idx_assoc_by_email < idx_associate_user


def test_logout_url_defined():
    assert hasattr(settings, "LOGOUT_URL")
    assert settings.LOGOUT_URL == "/logout/"


def test_social_auth_redirect_is_https_is_bool():
    assert hasattr(settings, "SOCIAL_AUTH_REDIRECT_IS_HTTPS")
    assert isinstance(settings.SOCIAL_AUTH_REDIRECT_IS_HTTPS, bool)


@override_settings(SOCIAL_AUTH_REDIRECT_IS_HTTPS=True)
def test_social_auth_redirect_is_https_override():
    assert settings.SOCIAL_AUTH_REDIRECT_IS_HTTPS is True


@patch("hope_documents.modules.social.pipeline.Group")
@patch("hope_documents.modules.social.pipeline.config")
def test_save_to_group_with_user_and_config(mock_config, mock_group):
    mock_config.NEW_USER_DEFAULT_GROUP = "Default Group"
    mock_user = MagicMock()
    mock_group_instance = MagicMock()
    mock_group.objects.get.return_value = mock_group_instance

    result = save_to_group(backend=MagicMock(), user=mock_user)

    mock_group.objects.get.assert_called_once_with(name="Default Group")
    mock_user.groups.add.assert_called_once_with(mock_group_instance)
    assert result == {}


@patch("hope_documents.modules.social.pipeline.Group")
@patch("hope_documents.modules.social.pipeline.config")
def test_save_to_group_no_user(mock_config, mock_group):
    mock_config.NEW_USER_DEFAULT_GROUP = "Default Group"

    result = save_to_group(backend=MagicMock(), user=None)

    mock_group.objects.get.assert_not_called()
    assert result == {}


@patch("hope_documents.modules.social.pipeline.Group")
@patch("hope_documents.modules.social.pipeline.config")
def test_save_to_group_no_default_group_config(mock_config, mock_group):
    mock_config.NEW_USER_DEFAULT_GROUP = None
    mock_user = MagicMock()

    result = save_to_group(backend=MagicMock(), user=mock_user)

    mock_group.objects.get.assert_not_called()
    mock_user.groups.add.assert_not_called()
    assert result == {}
