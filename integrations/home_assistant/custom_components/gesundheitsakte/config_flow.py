"""Configure a single explicitly authorized person through Home Assistant's UI."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .client import BridgeClient, BridgeError
from .const import (
    CONF_ALLOW_HTTP,
    CONF_BASE_URL,
    CONF_CATEGORIES,
    CONF_PANEL,
    CONF_PANEL_URL,
    CONF_PANEL_URLS,
    CONF_PERSON_ID,
    CONF_PERSON_LABEL,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    LOGIN_SCOPE,
    MAX_PANEL_URLS,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .protocol import (
    ProtocolError,
    Status,
    allowed_categories,
    instance_id,
    normalize_url,
    parse_panel_urls,
)


def _client(hass, user_input: dict) -> BridgeClient:
    return BridgeClient(
        async_get_clientsession(hass, verify_ssl=True),
        user_input[CONF_BASE_URL],
        user_input[CONF_TOKEN],
        allow_http=user_input.get(CONF_ALLOW_HTTP, False),
    )


def _options_schema(
    available: tuple[str, ...],
    current: dict | None = None,
    panel_url: str | None = None,
):
    """``panel_url`` (suggested browser address) only when the token may open the whole app."""
    current = current or {}
    fields = {
        vol.Required(
            CONF_SCAN_INTERVAL,
            default=current.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
        ): vol.All(
            vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL)
        ),
    }
    if available:
        selected = [
            category
            for category in current.get(CONF_CATEGORIES, [])
            if category in available
        ]
        fields[vol.Optional(CONF_CATEGORIES, default=selected)] = SelectSelector(
            SelectSelectorConfig(
                options=list(available), multiple=True, translation_key="category"
            )
        )
    if panel_url is not None:
        fields[vol.Optional(CONF_PANEL, default=current.get(CONF_PANEL, False))] = bool
        fields[
            vol.Optional(
                CONF_PANEL_URL, default=current.get(CONF_PANEL_URL) or panel_url
            )
        ] = str
        # Suggested instead of default: an emptied field must stay empty.
        extra = current.get(CONF_PANEL_URLS) or ""
        if isinstance(extra, list):
            extra = "\n".join(extra)
        fields[
            vol.Optional(CONF_PANEL_URLS, description={"suggested_value": extra})
        ] = TextSelector(TextSelectorConfig(multiline=True))
    return vol.Schema(fields)


def _options(
    user_input: dict, available: tuple[str, ...], panel_allowed: bool = False
) -> dict:
    selected = user_input.get(CONF_CATEGORIES, [])
    if not isinstance(selected, list) or not all(
        category in available for category in selected
    ):
        raise ProtocolError("invalid_categories")
    interval = int(user_input[CONF_SCAN_INTERVAL])
    if not MIN_SCAN_INTERVAL <= interval <= MAX_SCAN_INTERVAL:
        raise ProtocolError("invalid_interval")
    options = {CONF_SCAN_INTERVAL: interval, CONF_CATEGORIES: sorted(set(selected))}
    if panel_allowed and user_input.get(CONF_PANEL_URL):
        # The address the *browser* uses (often not the one Home Assistant uses).
        try:
            options[CONF_PANEL_URL] = normalize_url(
                user_input[CONF_PANEL_URL], allow_http=True
            )
        except ProtocolError:
            raise ProtocolError("invalid_panel_url") from None
    if panel_allowed:
        # Further browser addresses, e.g. plain HTTP at home next to HTTPS via Tailscale.
        extra = parse_panel_urls(
            user_input.get(CONF_PANEL_URLS),
            options.get(CONF_PANEL_URL),
            limit=MAX_PANEL_URLS,
        )
        if extra:
            options[CONF_PANEL_URLS] = extra
    if panel_allowed and user_input.get(CONF_PANEL):
        if CONF_PANEL_URL not in options:
            raise ProtocolError("invalid_panel_url")
        options[CONF_PANEL] = True
    return options


def _options_error(err: ProtocolError) -> str:
    code = str(err)
    return (
        code
        if code in ("invalid_panel_url", "invalid_panel_urls")
        else "invalid_options"
    )


def _panel_url(status: Status, base_url: str) -> str | None:
    return base_url if LOGIN_SCOPE in status.capabilities else None


def _password_selector():
    return TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


def _connection_error(err: Exception) -> str:
    if isinstance(err, ProtocolError):
        code = str(err)
        if code in {
            "invalid_url",
            "http_not_confirmed",
            "incompatible_version",
            "invalid_auth",
            "person_changed",
        }:
            return code
        return "invalid_response"
    if isinstance(err, BridgeError):
        if err.auth_failed:
            return "invalid_auth"
        if err.code == "redirect_not_allowed":
            return "redirect_not_allowed"
    return "cannot_connect"


class GesundheitsakteConfigFlow(ConfigFlow, domain=DOMAIN):
    """The setup wizard never exports data before a person and categories are confirmed."""

    VERSION = 1

    def __init__(self) -> None:
        self._connection: dict | None = None
        self._status: Status | None = None

    async def async_step_user(self, user_input: dict | None = None):
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                client = _client(self.hass, user_input)
                status = await client.status()
            except (BridgeError, ProtocolError) as err:
                errors["base"] = _connection_error(err)
            else:
                await self.async_set_unique_id(
                    instance_id(client.base_url, status.person_id)
                )
                self._abort_if_unique_id_configured()
                self._connection = {
                    CONF_BASE_URL: client.base_url,
                    CONF_TOKEN: user_input[CONF_TOKEN].strip(),
                    CONF_ALLOW_HTTP: user_input.get(CONF_ALLOW_HTTP, False),
                    CONF_PERSON_ID: status.person_id,
                    CONF_PERSON_LABEL: status.person_label,
                }
                self._status = status
                return await self.async_step_sensors()
        fields = vol.Schema(
            {
                vol.Required(
                    CONF_BASE_URL, default=(user_input or {}).get(CONF_BASE_URL, "")
                ): str,
                vol.Required(CONF_TOKEN): _password_selector(),
                vol.Optional(
                    CONF_ALLOW_HTTP,
                    default=(user_input or {}).get(CONF_ALLOW_HTTP, False),
                ): bool,
            }
        )
        return self.async_show_form(step_id="user", data_schema=fields, errors=errors)

    async def async_step_sensors(self, user_input: dict | None = None):
        if self._connection is None or self._status is None:
            return await self.async_step_user()
        available = allowed_categories(self._status.capabilities)
        panel_url = _panel_url(self._status, self._connection[CONF_BASE_URL])
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                options = _options(user_input, available, panel_url is not None)
            except ProtocolError as err:
                errors["base"] = _options_error(err)
            else:
                return self.async_create_entry(
                    title=f"Gesundheitsakte – {self._status.person_label}",
                    data=self._connection,
                    options=options,
                )
        return self.async_show_form(
            step_id="sensors",
            data_schema=_options_schema(available, user_input, panel_url),
            errors=errors,
            description_placeholders={"person": self._status.person_label},
        )

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict | None = None):
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            next_data = {**entry.data, CONF_TOKEN: user_input[CONF_TOKEN].strip()}
            try:
                status = await _client(self.hass, next_data).status(
                    entry.data[CONF_PERSON_ID]
                )
            except (BridgeError, ProtocolError) as err:
                errors["base"] = _connection_error(err)
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={
                        CONF_TOKEN: next_data[CONF_TOKEN],
                        CONF_PERSON_LABEL: status.person_label,
                    },
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_TOKEN): _password_selector()}),
            errors=errors,
            description_placeholders={"person": entry.data[CONF_PERSON_LABEL]},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry):
        return GesundheitsakteOptionsFlow()


class GesundheitsakteOptionsFlow(OptionsFlow):
    """Change explicit category selection and poll period without changing the credential."""

    async def async_step_init(self, user_input: dict | None = None):
        entry = self.config_entry
        try:
            status = await _client(self.hass, entry.data).status(
                entry.data[CONF_PERSON_ID]
            )
        except (BridgeError, ProtocolError) as err:
            return self.async_abort(reason=_connection_error(err))
        available = allowed_categories(status.capabilities)
        panel_url = _panel_url(status, entry.data[CONF_BASE_URL])
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                options = _options(user_input, available, panel_url is not None)
            except ProtocolError as err:
                errors["base"] = _options_error(err)
            else:
                return self.async_create_entry(title="", data=options)
        return self.async_show_form(
            step_id="init",
            data_schema=_options_schema(
                available, user_input or entry.options, panel_url
            ),
            errors=errors,
        )
