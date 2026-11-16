# Ghi chú học và chuẩn bị phỏng vấn — infra-ops-lab

Tài liệu dành cho Bảo. Mục đích: tự giải thích được từng phần của repo khi phỏng
vấn các vị trí System/Infra/DevOps/Network/Security fresher. Mỗi mục ghi tệp cần
mở. Đọc kèm `docs/evidence/` để nhớ con số thật.

> **Nguyên tắc khi trình bày:** đây là **lab cá nhân chạy bằng container**, không
> phải production. Kinh nghiệm thật trên server là ở Bubobot (Ubuntu, GitHub
> Actions, GitLab CI). Lab dùng để tập những thứ JD hỏi mà Bảo chưa làm ở công
> ty: Ansible, RHEL family, HAProxy, firewall nhiều lớp, SFTP, NFS, fail2ban.
> Repo được làm cùng trợ lý AI (Claude): AI soạn phần lớn code và chạy lệnh trên
> laptop của Bảo, log trong `docs/evidence` là output thật. **Trước khi phỏng vấn,
> Bảo nên tự chạy lại `scripts/lab.sh all` ít nhất một lần và tự làm lại 1–2 bài
> troubleshooting**, để nói "em đã chạy" là đúng. Khi bị hỏi sâu, nói thật phần
> nào đã chạy và phần nào chỉ đọc tài liệu.

---

## 0. Câu giới thiệu 60 giây (gợi ý)

> "Em dựng một lab nhỏ bằng Docker để tập vận hành hệ thống. Có ba subnet:
> management, app và edge, nối qua một router Linux. Router bật ip_forward, dùng
> nftables để lọc và NAT, và chạy dnsmasq làm DNS nội bộ. Ở subnet app có ba máy
> khác distro: Rocky Linux 9, Debian 12 và Ubuntu 24.04. Từ một control node, em
> dùng Ansible tạo user, khóa SSH chỉ cho key, tắt root login và password, cài
> fail2ban và firewall theo từng distro: firewalld, nftables, ufw. Em cũng cài
> Apache và Nginx làm hai backend sau HAProxy có health check, SFTP chroot cho đối
> tác, và NFSv4. Playbook chạy lần hai không thay đổi gì. Em viết hai script Python
> có pytest: một phân tích access log, một kiểm tra dịch vụ qua router. Em cũng
> dựng lỗi rồi sửa: route sai, firewall chặn, DNS sai làm HAProxy đánh dấu backend
> down, và quyền file SSH key. Khi dựng lab em còn gặp hai lỗi mạng Docker thật,
> có ghi lại cách tìm ra."

Chỉ nói những gì có trong bảng Verification của README.

---

## 1. Sơ đồ mạng (`compose.yaml`)

```
                 Internet
                    │ (Docker NAT)
          uplink 10.88.0.0/24
                    │ .2
 client ── edge ── router01 ── mgmt 10.88.10.0/24 ── control (.10, Ansible)
 .10   10.88.1.0/24 │ .254
                    │ .254
          app 10.88.20.0/24
     ┌──────────────┼───────────────┐
 debian01 .10    rocky01 .11     ubuntu01 .12
 HAProxy, SFTP,  Apache httpd    Nginx
 NFS server      NFS client      NFS client
```

- **Vì sao 4 mạng?** mgmt là nơi người quản trị và Ansible đứng; app là nơi chạy
  dịch vụ; edge là "bên ngoài" (người dùng, đối tác); uplink là đường ra
  Internet. Tách như vậy để luật firewall có ý nghĩa: ai được nói chuyện với ai.
- **Container làm "máy ảo":** mỗi máy chạy systemd như PID 1 nên `systemctl`,
  journald, firewalld, fail2ban hoạt động gần giống VM. Đổi lại phải chạy
  `privileged` (xem phần Giới hạn).
- **Route mặc định qua router:** script `images/common/lab-init.sh` chạy lúc
  "boot" đặt `default via 10.88.20.254` và resolver trỏ về router. Nó đóng vai
  DHCP/cloud-init.

**Câu hỏi hay gặp:** *"Một gói từ ubuntu01 đi ra Internet thế nào?"*
ubuntu01 → default route → router01 (eth app) → nftables `forward`: chỉ cho
80/443/123 ra uplink → `masquerade` đổi IP nguồn thành 10.88.0.2 → Docker NAT ra
Internet. Gói trả về khớp conntrack `established` nên được cho qua và đổi ngược
địa chỉ.

## 2. Router Linux (`roles/router`)

- `net.ipv4.ip_forward=1`: không có dòng này, Linux **không** chuyển gói giữa các
  interface (bài troubleshooting 01).
- **nftables** (`templates/nftables-router.conf.j2`):
  - `input`: gói gửi *tới* router. Chỉ mgmt được SSH; mgmt/app được hỏi DNS.
  - `forward`: gói *đi qua* router. Policy `drop`, rồi mở từng luồng: mgmt→app
    (22/80/443/8404), ra Internet chỉ 80/443/123, và các dịch vụ publish từ edge.
  - `nat prerouting`: **DNAT** edge:80/443 → HAProxy, edge:2222 → SFTP trên
    debian01. `ct status dnat` trong forward chỉ cho qua gói đã được DNAT.
  - `nat postrouting`: **masquerade** khi ra uplink.
  - Mỗi rule có `counter`: lúc sự cố, đọc counter để biết gói rơi vào rule nào.
- **Tên interface không ổn định trong Docker** (eth0/eth1/eth2 đổi theo lần tạo),
  nên role tìm interface theo IP rồi mới render template.
- **dnsmasq**: trả lời `*.lab.internal` (A + CNAME) và chuyển tiếp tên khác ra
  1.1.1.1/8.8.8.8.

**Câu hỏi:** *"iptables và nftables khác gì?"* nftables là framework mới thay
iptables trong kernel Linux, một cú pháp cho IPv4/IPv6/NAT, có set và map, nạp cả
ruleset một lần (atomic). Debian 12 và RHEL 9 mặc định dùng nftables;
firewalld trên Rocky cũng sinh rule nftables bên dưới.

## 3. Ansible (`ansible/`)

| Tệp | Ý nghĩa |
|---|---|
| `inventory/hosts.yml` | nhóm máy: routers, loadbalancers, web_apache, web_nginx, sftp_servers, nfs_* |
| `inventory/group_vars`, `host_vars` | biến theo nhóm/máy, ví dụ luật firewall riêng của debian01 |
| `playbooks/site.yml` | dựng toàn bộ lab, thứ tự: router trước để các máy khác có Internet và DNS |
| `playbooks/verify.yml` | kiểm tra chỉ đọc, sai là fail |
| `playbooks/audit.yml` | báo cáo PASS/FAIL/WARN, không bao giờ fail; chạy trước và sau site.yml |
| `roles/*` | mỗi role một việc, có `defaults`, `vars/<OS family>.yml`, `handlers`, `templates` |

Khái niệm cần nói được:

- **Idempotent:** chạy lại không đổi gì nếu hệ thống đã đúng. Bằng chứng:
  `raw-04` lần hai `changed=0`. Muốn idempotent thì dùng module (`template`,
  `lineinfile`, `user`, `firewalld`…) thay vì `shell`; `command` thì phải có
  `creates:` hoặc `changed_when: false` cho lệnh chỉ đọc.
- **Handler:** chỉ chạy khi có task báo `changed`, ví dụ reload sshd sau khi đổi
  config. `meta: flush_handlers` để áp dụng ngay giữa play.
- **validate:** `template ... validate: sshd -t -f %s`, `nft -c -f %s`,
  `haproxy -c -f %s`, `visudo -cf %s`. Cấu hình sai thì Ansible **không ghi file**,
  tránh tự khóa mình ngoài server.
- **Đa distro:** `include_vars: "{{ ansible_facts.os_family }}.yml"` chọn tên gói
  và service (httpd/apache2, sshd/ssh, nfs-utils/nfs-common).
- **Thứ tự an toàn khi đổi firewall từ xa:** thêm rule cho phép SSH từ mgmt
  *trước*, rồi mới gỡ service ssh mở cho mọi nguồn (`roles/firewall/tasks/firewalld.yml`).
- **ansible-lint profile production** và **yamllint** sạch (`raw-14`).

**Câu hỏi:** *"Ansible khác shell script thế nào?"* Ansible mô tả trạng thái
mong muốn, chạy song song nhiều máy qua SSH, không cần agent; module tự kiểm tra
trước khi đổi nên chạy lại an toàn; có inventory/biến để tách dữ liệu khỏi logic.

## 4. Gia cố SSH và hệ thống (`roles/users`, `ssh_hardening`, `hardening`)

- File drop-in `/etc/ssh/sshd_config.d/10-hardening.conf`: `PermitRootLogin no`,
  `PasswordAuthentication no`, `AuthenticationMethods publickey`,
  `MaxAuthTries 3`, `AllowGroups`. sshd lấy **giá trị đọc đầu tiên**, file này
  được include trước mặc định của distro nên thắng.
- Kiểm tra bằng `sshd -T` (cấu hình hiệu lực), không chỉ đọc file.
- Tài khoản: tạo `opsadmin` chỉ có key, sudo qua group `ops` (sudoers kiểm tra
  bằng `visudo`); xóa tài khoản thừa `labtest` (mật khẩu yếu) và `ubuntu`.
- **fail2ban**: đọc journald (`backend = systemd`), ban bằng nftables. Trong lab
  client brute force qua cổng 2222 bị ban sau 3 lần (`raw-11`). Không ban subnet
  mgmt để Ansible không tự khóa mình.
- sysctl: tắt `ip_forward` trên máy không phải router (Docker mặc định bật),
  tắt ICMP redirect/source route, bật syncookies. Chỉ dùng khóa `net.*` vì các khóa
  `kernel.*` dùng chung với máy host Docker.
- Quyền file: `/etc/shadow` (0000 trên RHEL, 0640 root:shadow trên Debian),
  `sshd_config` 0600, umask 027.

**Câu hỏi (ZALORA/Payoo):** *"Server bị brute force SSH, em làm gì?"*
1) Xác nhận bằng log (`journalctl -u ssh`, "Invalid user", IP nguồn);
2) chặn ngay (fail2ban/nftables, hoặc security group);
3) kiểm tra có đăng nhập thành công lạ không (`last`, "Accepted publickey");
4) gia cố lâu dài: key only, tắt root, AllowGroups, đổi cổng không phải biện pháp
   chính; 5) ghi lại timeline. Xem `docs/incident-report-ssh-bruteforce.md`.

## 5. Web và cân bằng tải (`roles/web_apache`, `web_nginx`, `haproxy`)

- Apache httpd trên Rocky, Nginx trên Ubuntu: hai backend khác phần mềm để luyện
  cả hai cấu hình. Log có **thời gian xử lý**: Nginx `rt=$request_time` (giây),
  Apache `%D` (micro giây).
- `/cgi-bin/report` trên Apache giả lập ứng dụng chậm: ngủ 20–400 ms, 5% trả 500.
  Đây là dữ liệu giả để có log thật cho script phân tích, **không phải** app thật.
- HAProxy: `balance roundrobin`, `option httpchk GET /healthz`, `inter 2s fall 3
  rise 2` (3 lần hỏng liên tiếp là DOWN, 2 lần tốt là UP). Backend khai báo bằng
  **tên DNS** với `resolvers`, nên DNS sai sẽ làm backend DOWN lúc chạy (bài 03).
- HTTPS: chứng chỉ **tự ký** cho `www.lab.internal`, HAProxy terminate TLS.
  `health_check.py` kiểm tra chữ ký, tên máy và số ngày còn hạn.
- Trang stats `:8404/stats` chỉ mở cho mgmt; runtime API qua socket
  (`echo "show stat" | socat stdio /run/haproxy/admin.sock`).

**Câu hỏi (LDC/Payoo):** *"L4TOUT, L4CON, L7STS trong HAProxy là gì?"*
L4TOUT: kết nối TCP hết thời gian (thường firewall DROP); L4CON: bị từ chối
(cổng đóng hoặc firewall REJECT); L7STS: TCP được nhưng HTTP trả mã sai. Đọc mã
này là biết nên nhìn tầng nào (bài 02 và 03).

## 6. SFTP chroot (`roles/sftp`)

- User `partner1` thuộc group `sftponly`, shell `nologin`.
- `Match Group sftponly` → `ChrootDirectory /srv/sftp/%u`, `ForceCommand
  internal-sftp`, tắt forwarding/TTY. Block Match phải nằm **cuối** sshd_config.
- Thư mục chroot phải thuộc root và không ai khác ghi được; user chỉ ghi được vào
  `upload/`. Key để ngoài chroot (`/etc/ssh/authorized_keys/%u`) để đối tác không
  sửa được key của chính mình.
- Đối tác vào qua router: edge:2222 → DNAT → debian01:22 (`raw-09`).

**Câu hỏi (Payoo):** *"SFTP và FTPS khác gì?"* SFTP chạy trên SSH (một cổng 22,
xác thực bằng key SSH). FTPS là FTP bọc TLS (cổng điều khiển 21/990 + dải cổng
passive cho data, chứng chỉ X.509), khó qua NAT/firewall hơn. Lab chỉ làm SFTP;
FTPS chưa làm.

## 7. NFS (`roles/nfs_server`, `nfs_client`)

- NFSv4 only (một cổng TCP 2049), export cho subnet app với `root_squash`: root
  trên client bị map thành `nobody` (`raw-10` thấy file thuộc 65534).
- Hai lỗi thật khi dựng (đáng kể khi phỏng vấn):
  1. `exportfs: /srv/nfs/shared does not support NFS export`: rootfs container là
     **overlayfs**, nfsd không export được. Sửa: gắn Docker volume (ext4) vào
     `/srv/nfs`.
  2. `Cannot export /, possibly unsupported filesystem or fsid= required`: NFSv4
     dựng "pseudo-root" từ `/`. Sửa: khai báo `fsid=0` tại `/srv/nfs`, client mount
     `server:/shared`.
- nfsd chạy trong kernel của máy host Docker, nên lab phụ thuộc kernel có nfsd.

## 8. Python (`tools/`, `tests/`)

- `log_analyzer.py`: đọc log Nginx/Apache/HAProxy (tự nhận dạng từng dòng, đọc
  được `.gz` và stdin), in phân bố status, top lỗi, p50/p95/p99, IP có nhiều 4xx
  (dấu hiệu quét), request theo backend; `--json`; `--max-error-rate` và
  `--max-p95-ms` trả exit 2 để dùng trong cron/CI cảnh báo.
  - p95 tính kiểu nearest-rank: sắp xếp, lấy phần tử thứ ceil(0,95 × n).
- `health_check.py`: đọc danh sách kiểm tra từ JSON; kiểu tcp (cả "phải đóng" để
  test firewall), http/https, dns (tự dựng gói DNS bằng `struct`, hỏi thẳng một DNS
  server), tls (hạn chứng chỉ). Chạy song song bằng ThreadPoolExecutor; exit 1 nếu
  có mục sai.
- Chỉ dùng thư viện chuẩn để chạy được trên mọi máy lab. pytest: 24 test, dùng
  HTTP server và DNS server giả chạy trong test.

**Câu hỏi:** *"Vì sao p95 mà không phải trung bình?"* Trung bình bị che bởi số
đông request nhanh; p95 cho biết 5% người dùng chậm nhất gặp gì, sát trải nghiệm
hơn và hay dùng trong SLO.

## 9. CI (`.github/workflows/ci.yml`)

- yamllint + ansible-lint (production), pytest + bandit, hadolint cho Dockerfile,
  và job integration: dựng lab trên runner GitHub, chạy site.yml hai lần (lần hai
  phải `changed=0`), verify, audit, phân tích log.
- Kết quả CI chỉ ghi vào README sau khi push và thấy chạy xanh.
- **Jenkins** (`Jenkinsfile`, `jenkins/`, `scripts/jenkins-local.sh`): Jenkins
  2.580.2 chạy tạm trong container, cấu hình hoàn toàn bằng code (plugins.txt,
  JCasC `casc.yaml`, Job DSL tạo job pipeline). Pipeline: checkout → yamllint →
  `ansible-playbook --syntax-check` → pytest (báo cáo JUnit) → bandit → chạy thử
  log_analyzer → đóng gói + SHA-256 + archive. Kết quả `raw-15`: SUCCESS, 24 test.
  - *Câu hỏi (Kyanon):* "Declarative và scripted pipeline khác gì?" Declarative có
    cấu trúc cố định (`pipeline { stages { stage { steps } } }`, `post`), dễ đọc
    và kiểm tra; scripted là Groovy tự do, linh hoạt hơn nhưng khó bảo trì.
  - Hai lỗi nhỏ khi viết script trên Windows: `curl.exe` của Git Bash không mở
    được `/tmp/...` và `/dev/null`; gọi API bằng mật khẩu cần CSRF crumb gắn với
    session, nên script tạo API token rồi dùng token.

## 10. Bài troubleshooting (`docs/troubleshooting/`)

| Bài | Triệu chứng | Nguyên nhân | Lệnh chính |
|---|---|---|---|
| 01 | control không SSH tới subnet app | router mất `ip_forward` | `ping` theo chặng, `traceroute`, `sysctl`, counter nft |
| 02 | HAProxy báo rocky01 DOWN | firewalld chặn 80 | stats L4TOUT/L4CON, `ss -ltn`, `curl` từ LB, `firewall-cmd --list-all` |
| 03 | HAProxy báo ubuntu01 DOWN | bản ghi DNS sai trên router | `show servers state`, `dig @router`, log dnsmasq |
| 04 | opsadmin bị "Permission denied (publickey)" | quyền `authorized_keys` sai | `ssh -v`, `journalctl -u ssh` "bad ownership or modes", `chmod` |
| 05 | hai lỗi mạng Docker khi dựng lab | `br_netfilter` + rule Docker | tcpdump hai đầu, conntrack, so counter rule trên host |

Cách kể một sự cố: **triệu chứng → khoanh vùng theo tầng (L3 route, L4 port,
L7 app/DNS) → bằng chứng → sửa → kiểm tra lại → phòng ngừa** (ví dụ thêm assert
vào role).

## 11. Câu hỏi phỏng vấn mẫu theo công ty

**SVTECH (System Engineer, RHEL/Ansible, hỗ trợ 24/7)**
1. Trên Rocky/RHEL, em mở cổng 80 chỉ cho một subnet bằng firewalld thế nào? (rich rule, `--permanent` + reload/immediate)
2. `dnf` và `yum`, EPEL là gì? Vì sao fail2ban cần EPEL?
3. SELinux trong lab của em thế nào? (container không bật SELinux; trên VM thật cần `semanage port`, `restorecon`, kiểm tra `ausearch`)
4. Em đảm bảo playbook không làm hỏng server đang chạy thế nào? (`--check --diff`, `validate`, chạy thử một máy với `--limit`, idempotent)
5. Lúc 2 giờ sáng web báo chậm, em kiểm tra theo thứ tự nào? (`uptime`/load, `free`, `df`, `ss`, log, p95 từ access log)

**LDC Việt Nam (Fresher DevOps: Debian/CentOS, Ansible, HAProxy, firewall, Docker networking)**
1. HAProxy health check của em cấu hình thế nào, `fall 3 rise 2` nghĩa là gì?
2. Phân biệt DNAT và masquerade/SNAT; vẽ đường đi gói từ client tới HAProxy.
3. Docker bridge network hoạt động thế nào? Em đã gặp lỗi gì với nó? (bài 05)
4. Viết một role Ansible cài Nginx cho cả Debian và RHEL thì xử lý khác biệt ra sao?
5. Vì sao chọn nftables thay vì iptables trên Debian 12?

**Payoo (Application Admin: Apache, Nginx, SFTP/FTPS, DNS, đọc log)**
1. Cấu hình SFTP chroot cần điều kiện gì về quyền thư mục?
2. Từ access log, em tìm endpoint lỗi nhiều nhất và độ trễ p95 thế nào? Demo `log_analyzer.py`.
3. Đối tác báo không kết nối được SFTP: các bước kiểm tra từ mạng tới xác thực?
4. Chứng chỉ sắp hết hạn: em phát hiện trước bằng cách nào? (`health_check.py` kiểu tls, `openssl x509 -enddate`)
5. Bản ghi CNAME và A khác nhau thế nào; TTL ảnh hưởng gì khi đổi IP?

**BioTuring (BIO Core: routing/subnetting, firewall, SSH key, Python, lưu trữ)**
1. Chia 10.88.0.0/16 thành các /24 cho từng vai trò; mỗi /24 có bao nhiêu host?
2. Vì sao chỉ cho SSH bằng key; em quản lý key cho nhiều người thế nào?
3. NFS `root_squash` là gì; khi nào dùng `no_root_squash`?
4. Script health check của em xử lý timeout và lỗi riêng từng mục thế nào?
5. Nếu một subnet không ra được Internet, em khoanh vùng thế nào? (bài 01)

**NetNam (hỗ trợ mạng và hệ thống)**
1. `ping` được mà web không vào được: nghĩ tới những nguyên nhân nào?
2. `traceroute` dừng ở chặng thứ hai nghĩa là gì?
3. DNS trả sai IP thì triệu chứng thế nào và kiểm tra bằng lệnh gì?
4. Khác nhau giữa firewall DROP và REJECT nhìn từ phía client?

**ZALORA (Junior Security Engineer)**
1. Các bước gia cố một Linux server mới em làm trong lab?
2. fail2ban hoạt động thế nào; rủi ro tự khóa mình là gì, em tránh ra sao?
3. Từ log web, dấu hiệu nào cho thấy đang bị quét? (nhiều 404 từ một IP, nhiều path lạ)
4. Báo cáo audit PASS/FAIL của em kiểm tra những gì, còn thiếu gì so với CIS Benchmark?
5. Container chạy `privileged` nguy hiểm thế nào; vì sao lab vẫn dùng và production không nên?

## 12. Đã và chưa kiểm chứng

Xem bảng Verification và Limitations trong README, cùng `docs/evidence/README.md`.
Không nói lab là production. Không nói đã dùng Ansible/HAProxy ở Bubobot.
