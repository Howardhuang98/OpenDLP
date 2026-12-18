"""Shared validation for Wi-Fi onboarding; no OS access or credential storage."""


def wifi_config(payload):
    keys = {'ssid', 'password', 'security', 'hidden', 'autoconnect', 'confirm'}
    if not isinstance(payload, dict) or set(payload) != keys:
        raise ValueError('请完整填写新增网络信息，不支持其他网络参数')
    if payload['confirm'] is not True:
        raise ValueError('请确认添加网络可能导致断线')
    for key in ('hidden', 'autoconnect'):
        if type(payload[key]) is not bool:
            raise ValueError('隐藏网络和自动连接选项必须为布尔值')
    ssid, password, security = payload['ssid'], payload['password'], payload['security']
    if not isinstance(ssid, str) or not ssid.strip() or any(ord(c) < 32 or ord(c) == 127 for c in ssid):
        raise ValueError('SSID 不能为空或包含控制字符')
    try:
        if len(ssid.encode('utf-8')) > 32:
            raise ValueError('SSID 的 UTF-8 长度不能超过 32 字节')
    except UnicodeEncodeError:
        raise ValueError('SSID 编码无效') from None
    if security not in ('wpa-psk', 'sae', 'open'):
        raise ValueError('仅支持 WPA2/WPA3 个人网络或开放网络；不支持企业账号认证')
    if not isinstance(password, str):
        raise ValueError('Wi-Fi 密码格式不正确')
    if security == 'open':
        if password:
            raise ValueError('开放网络请留空密码')
    else:
        # Deliberately support a conservative, portable printable ASCII subset.
        passphrase = 8 <= len(password) <= 63 and all(32 <= ord(c) <= 126 for c in password)
        raw_psk = security == 'wpa-psk' and len(password) == 64 and all(c in '0123456789abcdefABCDEF' for c in password)
        if not (passphrase or raw_psk):
            raise ValueError('密码需为 8–63 位可打印英文字符；WPA2 也支持 64 位十六进制 PSK')
    return dict(payload)
