"""Board functions behind CAN, TCP, MQTT, HTTP, ESP-NOW and BLE messages.

Network code runs in the tasks of the driver. It only puts whole messages into a queue, and the main
loop takes them out. Networks, passwords and addresses of servers come from bench_secrets.h, a file that
the user writes. Bench Flasher neither reads nor stores it.
"""

import hashlib

import mcu_link as link

SECRETS = """/* Copy this file to bench_secrets.h and enter your own values. Keep that copy private:
   leave it out of backups, exports and version control. Bench Flasher never reads it. */
#define BENCH_WIFI_SSID ""
#define BENCH_WIFI_PASSWORD ""
%s"""
MORE = {
    "MQTT": """/* Such as mqtt://192.168.1.10 or mqtts://broker.example with its certificate in BENCH_MQTT_CA. */
#define BENCH_MQTT_URI ""
#define BENCH_MQTT_USER ""
#define BENCH_MQTT_PASSWORD ""
/* #define BENCH_MQTT_CA "-----BEGIN CERTIFICATE-----\\n...\\n-----END CERTIFICATE-----\\n" */
""",
    "HTTP server": """/* Requests need the header "Authorization: Bearer <token>". Without a token values can only be read. */
#define BENCH_HTTP_TOKEN ""
""",
}
NAMES = ("BENCH_WIFI_SSID", "BENCH_WIFI_PASSWORD", "BENCH_MQTT_URI", "BENCH_MQTT_USER", "BENCH_MQTT_PASSWORD", "BENCH_HTTP_TOKEN")

QUEUE = """#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "esp_idf_version.h"
static QueueHandle_t bf_queues[%d];
/* Called from network tasks. Returns 0 when the message is too long or the queue is full. */
static uint8_t bf_arrive(uint8_t i, uint32_t code, const void *data, size_t n, uint8_t stale) {
  bf_packet_data p;
  if (n > BF_PACKET || !bf_queues[i]) return 0;
  memset(&p, 0, sizeof p);
  p.code = code; p.n = (uint16_t)n; p.stale = stale;
  if (n) memcpy(p.data, data, n);
  return xQueueSend(bf_queues[i], &p, 0) == pdTRUE;
}
"""
WIFI = """#include <string.h>
#include "esp_wifi.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "nvs_flash.h"
static volatile uint8_t bf_online, bf_joining;
static uint32_t bf_join_at;
static void bf_wifi_event(void *arg, esp_event_base_t base, int32_t id, void *data) {
  (void)arg; (void)data;
  if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) { bf_online = 0; bf_joining = 0; }
  if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) bf_online = 1;
  if (base == IP_EVENT && id == IP_EVENT_STA_LOST_IP) bf_online = 0;
}
/* Join again five seconds after a failure. */
static void bf_wifi_poll(void) {
  if (bf_joining || !BENCH_WIFI_SSID[0] || (bf_join_at && bf_now() - bf_join_at < 5000)) return;
  bf_join_at = bf_now() | 1; bf_joining = 1;
  if (esp_wifi_connect() != ESP_OK) bf_joining = 0;
}
static void bf_wifi_start(void) {
  wifi_init_config_t c = WIFI_INIT_CONFIG_DEFAULT();
  wifi_config_t w;
  nvs_flash_init();
  esp_netif_init();
  esp_event_loop_create_default();
  esp_netif_create_default_wifi_sta();
  if (esp_wifi_init(&c) != ESP_OK) { bf_joining = 1; return; }
  esp_wifi_set_storage(WIFI_STORAGE_RAM);
  esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID, bf_wifi_event, NULL, NULL);
  esp_event_handler_instance_register(IP_EVENT, ESP_EVENT_ANY_ID, bf_wifi_event, NULL, NULL);
  esp_wifi_set_mode(WIFI_MODE_STA);
  memset(&w, 0, sizeof w);
  strncpy((char *)w.sta.ssid, BENCH_WIFI_SSID, sizeof w.sta.ssid);
  strncpy((char *)w.sta.password, BENCH_WIFI_PASSWORD, sizeof w.sta.password);
  esp_wifi_set_config(WIFI_IF_STA, &w);
  esp_wifi_start();
}
"""
TCP = """#include <errno.h>
#include <fcntl.h>
#include "lwip/sockets.h"
static int bf_tcp = -1, bf_tcp_wait = -1;
static uint8_t bf_tcp_ready;
static uint32_t bf_tcp_at;
static void bf_tcp_close(void) { if (bf_tcp >= 0) close(bf_tcp); bf_tcp = -1; bf_tcp_ready = 0; }
static void bf_tcp_opened(void) {
  int on = 1, idle = 10, every = 5, count = 3;
  setsockopt(bf_tcp, SOL_SOCKET, SO_KEEPALIVE, &on, sizeof on); /* Finds a connection that broke without a word. */
  setsockopt(bf_tcp, IPPROTO_TCP, TCP_KEEPIDLE, &idle, sizeof idle);
  setsockopt(bf_tcp, IPPROTO_TCP, TCP_KEEPINTVL, &every, sizeof every);
  setsockopt(bf_tcp, IPPROTO_TCP, TCP_KEEPCNT, &count, sizeof count);
  setsockopt(bf_tcp, IPPROTO_TCP, TCP_NODELAY, &on, sizeof on);
  bf_tcp_ready = 1;
}
static void bf_tcp_poll(void) {
  struct sockaddr_in a;
  if (!bf_online) { bf_tcp_close(); if (bf_tcp_wait >= 0) close(bf_tcp_wait); bf_tcp_wait = -1; return; }
  memset(&a, 0, sizeof a);
  a.sin_family = AF_INET; a.sin_port = htons(%(port)d);
%(open)s}
static int16_t bf_tcp_read(void) {
  static uint8_t data[128];
  static int at, size;
  if (!bf_tcp_ready) { at = size = 0; return -1; }
  if (at >= size) {
    at = 0; size = recv(bf_tcp, data, sizeof data, 0);
    if (!size || (size < 0 && errno != EAGAIN && errno != EWOULDBLOCK)) bf_tcp_close();
    if (size <= 0) { size = 0; return -1; }
  }
  return data[at++];
}
/* A partner that does not read is disconnected, so that the main loop never waits for it. */
static void bf_tcp_write(const uint8_t *data, uint16_t n) {
  if (bf_tcp_ready && send(bf_tcp, data, n, 0) != (int)n) bf_tcp_close();
}
"""
TCP_SERVER = """  if (bf_tcp_wait < 0) {
    int on = 1;
    if (bf_tcp_at && bf_now() - bf_tcp_at < 3000) return;
    bf_tcp_at = bf_now() | 1;
    bf_tcp_wait = socket(AF_INET, SOCK_STREAM, 0);
    if (bf_tcp_wait < 0) return;
    setsockopt(bf_tcp_wait, SOL_SOCKET, SO_REUSEADDR, &on, sizeof on);
    fcntl(bf_tcp_wait, F_SETFL, O_NONBLOCK);
    a.sin_addr.s_addr = htonl(INADDR_ANY);
    if (bind(bf_tcp_wait, (struct sockaddr *)&a, sizeof a) || listen(bf_tcp_wait, 1)) { close(bf_tcp_wait); bf_tcp_wait = -1; return; }
  }
  {
    int next = accept(bf_tcp_wait, NULL, NULL);
    if (next < 0) return;
    if (bf_tcp >= 0) { close(next); return; } /* One partner at a time. */
    fcntl(next, F_SETFL, O_NONBLOCK);
    bf_tcp = next;
    bf_tcp_opened();
  }
"""
TCP_CLIENT = """  if (bf_tcp_ready) return;
  if (bf_tcp >= 0) {
    fd_set done;
    struct timeval none = {0, 0};
    int error = 0;
    socklen_t size = sizeof error;
    FD_ZERO(&done); FD_SET(bf_tcp, &done);
    if (select(bf_tcp + 1, NULL, &done, NULL, &none) == 1) {
      if (getsockopt(bf_tcp, SOL_SOCKET, SO_ERROR, &error, &size) || error) bf_tcp_close(); else bf_tcp_opened();
    } else if (bf_now() - bf_tcp_at > 5000) bf_tcp_close();
    return;
  }
  if (bf_tcp_at && bf_now() - bf_tcp_at < 3000) return;
  bf_tcp_at = bf_now() | 1;
  bf_tcp = socket(AF_INET, SOCK_STREAM, 0);
  if (bf_tcp < 0) return;
  fcntl(bf_tcp, F_SETFL, O_NONBLOCK);
  a.sin_addr.s_addr = inet_addr("%s");
  if (connect(bf_tcp, (struct sockaddr *)&a, sizeof a) && errno != EINPROGRESS) bf_tcp_close();
"""
MQTT = """#include "mqtt_client.h"
static esp_mqtt_client_handle_t bf_mqtt;
static volatile uint8_t bf_mqtt_up;
static const char *const bf_topics[] = {%(topics)s};
static const struct { const char *topic; uint32_t code; } bf_subscribed[] = {%(subscribed)s};
static void bf_mqtt_event(void *arg, esp_event_base_t base, int32_t id, void *data) {
  esp_mqtt_event_handle_t e = (esp_mqtt_event_handle_t)data;
  unsigned k;
  (void)arg; (void)base;
  if (id == MQTT_EVENT_CONNECTED) {
    for (k = 0; k < %(count)d; ++k) esp_mqtt_client_subscribe(bf_mqtt, bf_subscribed[k].topic, 0);
    bf_mqtt_up = 1;
  }
  if (id == MQTT_EVENT_DISCONNECTED) bf_mqtt_up = 0;
  if (id != MQTT_EVENT_DATA || e->current_data_offset || e->data_len != e->total_data_len) return;
  for (k = 0; k < %(count)d; ++k)
    if ((int)strlen(bf_subscribed[k].topic) == e->topic_len && !memcmp(bf_subscribed[k].topic, e->topic, e->topic_len))
      bf_arrive(%(link)d, bf_subscribed[k].code, e->data, e->data_len, e->retain);
}
static void bf_mqtt_start(void) {
  esp_mqtt_client_config_t c;
  if (!BENCH_MQTT_URI[0]) return;
  memset(&c, 0, sizeof c);
#if ESP_IDF_VERSION_MAJOR >= 5
  c.broker.address.uri = BENCH_MQTT_URI;
  if (BENCH_MQTT_USER[0]) { c.credentials.username = BENCH_MQTT_USER; c.credentials.authentication.password = BENCH_MQTT_PASSWORD; }
#ifdef BENCH_MQTT_CA
  c.broker.verification.certificate = BENCH_MQTT_CA;
#endif
#else
  c.uri = BENCH_MQTT_URI;
  if (BENCH_MQTT_USER[0]) { c.username = BENCH_MQTT_USER; c.password = BENCH_MQTT_PASSWORD; }
#ifdef BENCH_MQTT_CA
  c.cert_pem = BENCH_MQTT_CA;
#endif
#endif
  bf_mqtt = esp_mqtt_client_init(&c);
  if (!bf_mqtt) return;
  esp_mqtt_client_register_event(bf_mqtt, (esp_mqtt_event_id_t)ESP_EVENT_ANY_ID, bf_mqtt_event, NULL);
  esp_mqtt_client_start(bf_mqtt);
}
"""
HTTP = """#include "esp_http_server.h"
static uint16_t bf_body(uint8_t i, uint8_t index, uint8_t *out);
static httpd_handle_t bf_http;
/* With a token every request needs it. Without one values can only be read. */
static uint8_t bf_http_allowed(httpd_req_t *r, uint8_t change) {
  static const char wanted[] = "Bearer " BENCH_HTTP_TOKEN;
  char got[sizeof wanted + 1];
  uint8_t wrong = 0;
  size_t k;
  if (!BENCH_HTTP_TOKEN[0]) return !change;
  memset(got, 0, sizeof got);
  if (httpd_req_get_hdr_value_len(r, "Authorization") != sizeof wanted - 1) return 0;
  if (httpd_req_get_hdr_value_str(r, "Authorization", got, sizeof got) != ESP_OK) return 0;
  for (k = 0; k < sizeof wanted; ++k) wrong |= (uint8_t)(got[k] ^ wanted[k]);
  return !wrong;
}
static esp_err_t bf_http_answer(httpd_req_t *r, const char *status, const char *text, int n) {
  httpd_resp_set_status(r, status);
  httpd_resp_set_type(r, "text/plain");
  return httpd_resp_send(r, text, n);
}
static esp_err_t bf_http_get(httpd_req_t *r) {
  uint8_t body[BF_PACKET];
  uint16_t n;
  if (!bf_http_allowed(r, 0)) return bf_http_answer(r, "401 Unauthorized", "", 0);
  n = bf_body(%(link)d, (uint8_t)(uintptr_t)r->user_ctx, body);
  if (n == 0xffff) return bf_http_answer(r, "503 Service Unavailable", "unknown", 7);
  return bf_http_answer(r, "200 OK", (const char *)body, n);
}
static esp_err_t bf_http_post(httpd_req_t *r) {
  char body[BF_PACKET];
  size_t at = 0;
  if (!bf_http_allowed(r, 1)) return bf_http_answer(r, "401 Unauthorized", "", 0);
  if (r->content_len > sizeof body) return bf_http_answer(r, "413 Payload Too Large", "", 0);
  while (at < r->content_len) {
    int n = httpd_req_recv(r, body + at, r->content_len - at);
    if (n <= 0) return ESP_FAIL;
    at += (size_t)n;
  }
  /* The main loop checks the numbers later, so this only says that the text arrived. */
  if (!bf_arrive(%(link)d, (uint32_t)(uintptr_t)r->user_ctx, body, at, 0)) return bf_http_answer(r, "503 Service Unavailable", "busy", 4);
  return bf_http_answer(r, "202 Accepted", "", 0);
}
static void bf_http_start(void) {
  static const struct { const char *path; uint8_t post; uint32_t code; } pages[] = {%(pages)s};
  httpd_config_t c = HTTPD_DEFAULT_CONFIG();
  unsigned k;
  c.server_port = %(port)d; c.max_uri_handlers = %(count)d;
  if (httpd_start(&bf_http, &c) != ESP_OK) { bf_http = NULL; return; }
  for (k = 0; k < %(count)d; ++k) {
    httpd_uri_t u;
    memset(&u, 0, sizeof u);
    u.uri = pages[k].path; u.method = pages[k].post ? HTTP_POST : HTTP_GET;
    u.handler = pages[k].post ? bf_http_post : bf_http_get; u.user_ctx = (void *)(uintptr_t)pages[k].code;
    httpd_register_uri_handler(bf_http, &u);
  }
}
"""
NOW = """#include "esp_now.h"
static const uint8_t bf_peer[6] = {%(peer)s};
#if ESP_IDF_VERSION_MAJOR >= 5
static void bf_now_arrived(const esp_now_recv_info_t *from, const uint8_t *data, int n) {
  const uint8_t *sender = from->src_addr;
#else
static void bf_now_arrived(const uint8_t *sender, const uint8_t *data, int n) {
#endif
  if (%(any)d || !memcmp(sender, bf_peer, 6)) if (n > 0) bf_arrive(%(link)d, data[0], data + 1, (size_t)n - 1, 0);
}
static uint8_t bf_now_send(uint32_t code, const uint8_t *data, uint16_t n) {
  uint8_t out[BF_PACKET + 1];
  out[0] = (uint8_t)code; memcpy(out + 1, data, n);
  return esp_now_send(bf_peer, out, (size_t)n + 1) == ESP_OK;
}
static void bf_now_start(void) {
  esp_now_peer_info_t p;
  if (!BENCH_WIFI_SSID[0]) esp_wifi_set_channel(%(channel)d, WIFI_SECOND_CHAN_NONE); /* A joined network decides the channel. */
  if (esp_now_init() != ESP_OK) return;
  esp_now_register_recv_cb(bf_now_arrived);
  memset(&p, 0, sizeof p);
  memcpy(p.peer_addr, bf_peer, 6); p.ifidx = WIFI_IF_STA;
  esp_now_add_peer(&p);
}
"""
BLE = """#include "esp_bt.h"
#include "esp_bt_main.h"
#include "esp_gap_ble_api.h"
#include "esp_gatts_api.h"
#include "esp_gatt_common_api.h"
#include "nvs_flash.h"
#define BF_BLE_ROWS %(rows)d
static uint8_t bf_ble_ids[%(count)d + 1][16] = {%(ids)s}; /* The service, then each message. */
static const uint16_t bf_ble_primary = ESP_GATT_UUID_PRI_SERVICE, bf_ble_declare = ESP_GATT_UUID_CHAR_DECLARE, bf_ble_config = ESP_GATT_UUID_CHAR_CLIENT_CONFIG;
static const uint8_t bf_ble_write = ESP_GATT_CHAR_PROP_BIT_WRITE, bf_ble_notify = ESP_GATT_CHAR_PROP_BIT_NOTIFY;
static uint8_t bf_ble_none[2];
static const esp_gatts_attr_db_t bf_ble_table[BF_BLE_ROWS] = {
%(table)s};
static const struct { uint32_t code; uint8_t send, row; } bf_ble_messages[%(count)d] = {%(messages)s};
static uint16_t bf_ble_handles[BF_BLE_ROWS], bf_ble_connection, bf_ble_most = 20;
static esp_gatt_if_t bf_ble_port;
static volatile uint8_t bf_ble_up, bf_ble_wanted[%(count)d];
static uint8_t bf_ble_set;
static uint8_t bf_ble_seen[21] = {2, 1, 6, 17, 7}, bf_ble_name[] = {%(size)d + 1, 9, %(name)s};
static void bf_ble_offer(void) {
  esp_ble_adv_params_t a;
  memset(&a, 0, sizeof a);
  a.adv_int_min = 0xa0; a.adv_int_max = 0x140; a.adv_type = ADV_TYPE_IND; a.own_addr_type = BLE_ADDR_TYPE_PUBLIC;
  a.channel_map = ADV_CHNL_ALL; a.adv_filter_policy = ADV_FILTER_ALLOW_SCAN_ANY_CON_ANY;
  esp_ble_gap_start_advertising(&a);
}
static void bf_ble_gap(esp_gap_ble_cb_event_t event, esp_ble_gap_cb_param_t *p) {
  if (event == ESP_GAP_BLE_ADV_DATA_RAW_SET_COMPLETE_EVT) bf_ble_set |= 1;
  if (event == ESP_GAP_BLE_SCAN_RSP_DATA_RAW_SET_COMPLETE_EVT) bf_ble_set |= 2;
  if (bf_ble_set == 3) { bf_ble_set = 4; bf_ble_offer(); }
  if (event == ESP_GAP_BLE_SEC_REQ_EVT) esp_ble_gap_security_rsp(p->ble_security.ble_req.bd_addr, true);
}
static void bf_ble_event(esp_gatts_cb_event_t event, esp_gatt_if_t port, esp_ble_gatts_cb_param_t *p) {
  unsigned k;
  if (event == ESP_GATTS_REG_EVT) {
    bf_ble_port = port;
    memcpy(bf_ble_seen + 5, bf_ble_ids[0], 16);
    esp_ble_gap_config_adv_data_raw(bf_ble_seen, sizeof bf_ble_seen);
    esp_ble_gap_config_scan_rsp_data_raw(bf_ble_name, sizeof bf_ble_name);
    esp_ble_gatts_create_attr_tab(bf_ble_table, port, BF_BLE_ROWS, 0);
  }
  if (event == ESP_GATTS_CREAT_ATTR_TAB_EVT && p->add_attr_tab.status == ESP_GATT_OK && p->add_attr_tab.num_handle == BF_BLE_ROWS) {
    memcpy(bf_ble_handles, p->add_attr_tab.handles, sizeof bf_ble_handles);
    esp_ble_gatts_start_service(bf_ble_handles[0]);
  }
  if (event == ESP_GATTS_CONNECT_EVT) {
    bf_ble_connection = p->connect.conn_id; bf_ble_most = 20; bf_ble_up = 1;
%(encrypt)s  }
  if (event == ESP_GATTS_MTU_EVT) bf_ble_most = p->mtu.mtu - 3;
  if (event == ESP_GATTS_DISCONNECT_EVT) {
    bf_ble_up = 0;
    for (k = 0; k < %(count)d; ++k) bf_ble_wanted[k] = 0;
    bf_ble_offer();
  }
  if (event != ESP_GATTS_WRITE_EVT || p->write.is_prep) return;
  for (k = 0; k < %(count)d; ++k) {
    if (!bf_ble_messages[k].send && p->write.handle == bf_ble_handles[bf_ble_messages[k].row])
      bf_arrive(%(link)d, bf_ble_messages[k].code, p->write.value, p->write.len, 0);
    if (bf_ble_messages[k].send && p->write.handle == bf_ble_handles[bf_ble_messages[k].row + 1] && p->write.len == 2)
      bf_ble_wanted[k] = p->write.value[0] & 1;
  }
}
/* Fails when nobody asked for the message or when it does not fit into one notification. */
static uint8_t bf_ble_send(uint8_t index, const uint8_t *data, uint16_t n) {
  if (!bf_ble_up || !bf_ble_wanted[index] || n > bf_ble_most) return 0;
  return esp_ble_gatts_send_indicate(bf_ble_port, bf_ble_connection, bf_ble_handles[bf_ble_messages[index].row], n, (uint8_t *)data, false) == ESP_OK;
}
static void bf_ble_start(void) {
  nvs_flash_init();
%(controller)s  if (esp_bluedroid_init() != ESP_OK || esp_bluedroid_enable() != ESP_OK) return;
  esp_ble_gatts_register_callback(bf_ble_event);
  esp_ble_gap_register_callback(bf_ble_gap);
%(security)s  esp_ble_gatt_set_local_mtu(100);
  esp_ble_gatts_app_register(0);
}
"""
ENCRYPT = "    esp_ble_set_encryption(p->connect.remote_bda, ESP_BLE_SEC_ENCRYPT);\n"
SECURITY = """  {
    esp_ble_auth_req_t bond = ESP_LE_AUTH_REQ_SC_BOND;
    esp_ble_io_cap_t none = ESP_IO_CAP_NONE;
    uint8_t keys = ESP_BLE_ENC_KEY_MASK | ESP_BLE_ID_KEY_MASK, size = 16;
    esp_ble_gap_set_security_param(ESP_BLE_SM_AUTHEN_REQ_MODE, &bond, sizeof bond);
    esp_ble_gap_set_security_param(ESP_BLE_SM_IOCAP_MODE, &none, sizeof none);
    esp_ble_gap_set_security_param(ESP_BLE_SM_MAX_KEY_SIZE, &size, sizeof size);
    esp_ble_gap_set_security_param(ESP_BLE_SM_SET_INIT_KEY, &keys, sizeof keys);
    esp_ble_gap_set_security_param(ESP_BLE_SM_SET_RSP_KEY, &keys, sizeof keys);
  }
"""
CONTROLLER = {
    "Arduino": "  if (!btStart()) return;\n",
    "ESP-IDF": """  esp_bt_controller_config_t c = BT_CONTROLLER_INIT_CONFIG_DEFAULT();
  esp_bt_controller_mem_release(ESP_BT_MODE_CLASSIC_BT);
  if (esp_bt_controller_init(&c) != ESP_OK || esp_bt_controller_enable(ESP_BT_MODE_BLE) != ESP_OK) return;
""",
}


def uuid(k, code=None):
    """Stable identifier of a BLE service or of one of its messages, in the usual order."""
    raw = bytearray(hashlib.sha256(b"bench " + k["id"].encode()).digest()[:16])
    raw[6], raw[8] = raw[6] & 15 | 0x40, raw[8] & 63 | 0x80
    raw[2:4] = (0 if code is None else code + 1).to_bytes(2, "big")
    return bytes(raw)


def uuid_text(k, code=None):
    x = uuid(k, code).hex()
    return "-".join((x[:8], x[8:12], x[12:16], x[16:20], x[20:]))


def path(m):
    return "/" + link.topic(m).lstrip("/")


def _string(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _bytes(data):
    return ", ".join(map(str, data))


def _mqtt(i, k):
    own = link.items(k)
    receive = [m for m in own if not m["send"]]
    subscribed = ", ".join(f"{{{_string(link.topic(m))}, {m['code']}}}" for m in receive)
    return MQTT % dict(topics=", ".join(_string(link.topic(m)) for m in own), subscribed=subscribed or '{"", 0}', count=len(receive), link=i)


def _http(i, k):
    own = link.items(k)
    pages = ", ".join(f"{{{_string(path(m))}, {int(not m['send'])}, {n if m['send'] else m['code']}}}" for n, m in enumerate(own))
    return HTTP % dict(link=i, pages=pages, count=len(own), port=k["port"])


def _ble(i, k, fw):
    own, rows, messages = link.items(k), [], []
    secret = "_ENCRYPTED" if k["secure"] else ""
    row = lambda kind, uuid_, perm, most, size, value: f"  {{{{{kind}}}, {{{uuid_}, ESP_GATT_PERM_{perm}, {most}, {size}, (uint8_t *){value}}}}},\n"
    fixed = lambda name, value, size: row("ESP_GATT_AUTO_RSP", f"ESP_UUID_LEN_16, (uint8_t *)&{name}", "READ", size, size, value)
    rows.append(fixed("bf_ble_primary", "bf_ble_ids[0]", 16))
    for n, m in enumerate(own, 1):
        size = max(1, link.length(k, m))
        rows.append(fixed("bf_ble_declare", "&bf_ble_notify" if m["send"] else "&bf_ble_write", 1))
        messages.append(f"{{{m['code']}, {int(m['send'])}, {len(rows)}}}")
        rows.append(row("ESP_GATT_AUTO_RSP", f"ESP_UUID_LEN_128, bf_ble_ids[{n}]", ("READ" if m["send"] else "WRITE") + secret, size, 0, "NULL"))
        if m["send"]:
            both = f"READ{secret} | ESP_GATT_PERM_WRITE{secret}"
            rows.append(row("ESP_GATT_AUTO_RSP", "ESP_UUID_LEN_16, (uint8_t *)&bf_ble_config", both, 2, 2, "bf_ble_none"))
    ids = ", ".join("{" + _bytes(x[::-1]) + "}" for x in [uuid(k)] + [uuid(k, m["code"]) for m in own])
    name = k["name"][:28].encode()
    return BLE % dict(
        rows=len(rows), count=len(own), ids=ids, table="".join(rows), messages=", ".join(messages), size=len(name), name=_bytes(name), link=i,
        encrypt=ENCRYPT * k["secure"], security=SECURITY * k["secure"], controller=CONTROLLER[fw],
    )


def _now(i, k):
    peer = link.hardware(k["peer"])
    return NOW % dict(peer=_bytes(peer), any=int(peer == b"\xff" * 6), link=i, channel=k["channel"])


def _can(i, k):
    """(read, send, connected) of a CAN bus."""
    extended = int(k["extended"])
    if k["bus"] == "CAN":  # Uno R4
        read = (
            "{ if (!CAN.available()) return 0; CanMsg f = CAN.read(); uint8_t k; "
            f"if (f.isExtendedId() != {bool(extended) and 'true' or 'false'} || f.data_length > 8) {{ p->n = 0; p->code = 0xffffffffUL; return 1; }} "
            f"p->code = f.{'getExtendedId' if extended else 'getStandardId'}(); p->n = f.data_length; p->stale = 0; "
            "for (k = 0; k < p->n; ++k) p->data[k] = f.data[k]; return 1; }"
        )
        kind = "CanExtendedId" if extended else "CanStandardId"
        return read, f"{{ CanMsg f({kind}(code), (uint8_t)n, data); return bf_can_ready && CAN.write(f) > 0; }}", "return bf_can_ready;"
    read = (
        "{ twai_message_t f; bf_can_mend(); if (!bf_can_read(&f)) return 0; p->n = 0; p->stale = 0; "
        f"if (f.rtr || f.extd != {extended} || f.data_length_code > 8) {{ p->code = 0xffffffffUL; return 1; }} "  # Known by nobody.
        "p->code = f.identifier; p->n = f.data_length_code; memcpy(p->data, f.data, p->n); return 1; }"
    )
    send = (
        f"{{ twai_message_t f; memset(&f, 0, sizeof f); f.extd = {extended}; f.identifier = code; f.data_length_code = (uint8_t)n; "
        "memcpy(f.data, data, n); return twai_transmit(&f, 0) == ESP_OK; }"
    )
    return read, send, "return bf_can_running();"


MEND = """#include <string.h>
static uint8_t bf_can_running(void) { twai_status_info_t s; return twai_get_status_info(&s) == ESP_OK && s.state == TWAI_STATE_RUNNING; }
/* Too many errors switch the controller off. Try again every second. */
static void bf_can_mend(void) {
  static uint32_t at;
  twai_status_info_t s;
  if (bf_now() - at < 1000 || twai_get_status_info(&s) != ESP_OK) return;
  at = bf_now();
  if (s.state == TWAI_STATE_BUS_OFF) twai_initiate_recovery();
  if (s.state == TWAI_STATE_STOPPED) twai_start();
}"""


def can_mode(d):
    """How the CAN controller of an ESP32 has to start."""
    return next(("LISTEN_ONLY" if k["listen"] else "NORMAL" for k in link.links(d) if k["bus"] == "TWAI"), "LISTEN_ONLY")


def example(d):
    """The file that shows which private values the program needs, or None."""
    found = {k["kind"] if link.packets(k) else k["bus"] for k in link.links(d) if link.networked(k)} - {"BLE"}
    return SECRETS % "".join(MORE[x] for x in MORE if x in found) if found - {"ESP-NOW"} else None


def attach(d, code, init, switch, watched):
    """Add the drivers. code collects declarations, init the statements of the start."""
    found = link.links(d)
    if not any(link.packets(k) or k["bus"] == "TCP" for k in found):
        if watched:
            switch("uint8_t bf_link_up(uint8_t i)", ["return 1;"] * len(found), "return 0;")
        return
    fw = d["framework"]
    wifi = [k for k in found if link.networked(k) and k["kind"] != "BLE"]
    queued = [i for i, k in enumerate(found) if k["kind"] in link.NETWORK]
    code.append(f"#define BF_PACKET {link.packet_size(d)}\n{link.PACKET_TYPE}")
    if wifi:
        code.append('#if __has_include("bench_secrets.h")\n#include "bench_secrets.h"\n#endif')
        code.extend(f'#ifndef {name}\n#define {name} ""\n#endif' for name in NAMES)
    if queued:
        code.append(QUEUE % len(found))
        init += [f"bf_queues[{i}] = xQueueCreate(8, sizeof(bf_packet_data));" for i in queued]
    if wifi:
        code.append(WIFI)
        init.append("bf_wifi_start();")
    read, send, up = [], [], []
    take = "return xQueueReceive(bf_queues[i], p, 0) == pdTRUE;"
    for i, k in enumerate(found):
        kind = k["kind"]
        row = ("return 0;", "return 0;", "return 1;")
        if k["bus"] == "TCP":
            code.append(TCP % dict(port=k["port"], open=TCP_CLIENT % k["peer"] if k["peer"] else TCP_SERVER))
            row = ("return 0;", "return 0;", "return bf_tcp_ready;")
        elif kind == "CAN":
            if k["bus"] == "TWAI":
                code.append(MEND)
            row = _can(i, k)
        elif kind == "MQTT":
            code.append(_mqtt(i, k))
            init.append("bf_mqtt_start();")
            row = (take, f"return bf_mqtt_up && esp_mqtt_client_enqueue(bf_mqtt, bf_topics[index], (const char *)data, n, 0, {int(k['retain'])}, true) >= 0;", "return bf_mqtt_up;")
        elif kind == "HTTP server":
            code.append(_http(i, k))
            init.append("bf_http_start();")
            row = (take, "return 0;", "return bf_online && bf_http;")
        elif kind == "ESP-NOW":
            code.append(_now(i, k))
            init.append("bf_now_start();")
            row = (take, "return bf_now_send(code, data, n);", "return 1;")
        elif kind == "BLE":
            code.append(_ble(i, k, fw))
            init.append("bf_ble_start();")
            row = (take, "return bf_ble_send(index, data, n);", "return bf_ble_up;")
        for rows, text in zip((read, send, up), row):
            rows.append(text)
    if any(map(link.packets, found)):
        switch("uint8_t bf_packet_read(uint8_t i, bf_packet_data *p)", read, "return 0;")
        switch("uint8_t bf_packet_send(uint8_t i, uint8_t index, uint32_t code, const uint8_t *data, uint16_t n)", send, "return 0;")
    if watched:
        switch("uint8_t bf_link_up(uint8_t i)", up, "return 0;")


def polls(d):
    """Statements that the main loop runs before the rules."""
    found = link.links(d)
    if any(link.networked(k) and k["kind"] != "BLE" for k in found):
        yield "bf_wifi_poll();"
    if any(k["bus"] == "TCP" for k in found):
        yield "bf_tcp_poll();"


def settings(d):
    """sdkconfig lines for ESP-IDF."""
    found = [k for k in link.links(d) if link.networked(k)]
    if not found:
        return ""
    out = "" if d["system"].get("ota") else "CONFIG_PARTITION_TABLE_SINGLE_APP_LARGE=y\n"
    if any(k["kind"] == "BLE" for k in found):
        out += "CONFIG_BT_ENABLED=y\nCONFIG_BT_BLUEDROID_ENABLED=y\nCONFIG_BT_CLASSIC_ENABLED=n\n"
        out += "CONFIG_BT_BLE_42_FEATURES_SUPPORTED=y\nCONFIG_BT_BLE_50_FEATURES_SUPPORTED=n\n"
    return out
