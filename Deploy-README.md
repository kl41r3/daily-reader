# Daily Reading — 部署与运维指南

## 这是什么？

一个每日更新、无后端、纯静态的英文精读网站。每天清晨，一条经过严格筛选的英文原文段落（90-360 词）被推送上网，供给高级英语学习者做**默诵和逐词精读**。

内容来源是公版英文原著（Project Gutenberg，1850-1928 年间），由 DeepSeek LLM 在整本书中执行 map-reduce 扫描，挑出最值得精读的一段。选文标准极其严苛：

- **要**：接触现实的写作——历史事件、战争、探险、科学观察、书信、演说、游记、回忆录、具体场景
- **不要**：说教、人生建议、抽象哲学、心灵鸡汤、TED 腔、AI 味英语、英语译文

站点输出为 RSS 阅读器风格页面 + Atom feed，Prussian blue 配色，支持暗色/亮色模式。

## 架构总览

```
┌──────────────────────────────────────────────┐
│                   daily pipeline               │
│  (cron/systemd timer, 每天清晨 06:30 触发)     │
├──────────────────────────────────────────────┤
│  1. refresh_pool()                            │
│     ├─ Gutendex API → 11 个 topic 各取 2 页    │
│     └─ Marginalian RSS → 最近 30 篇           │
│     ↓                                         │
│  2. pick_work()  (weighted-random)            │
│     ├─ Bucket 轮转 (speech:5 > letter:4 > …)  │
│     ├─ 按√downloads 加权随机                   │
│     ├─ 已服务作品永不重复                       │
│     └─ 同一作者 30 天内冷却                     │
│     ↓                                         │
│  3. produce_today()                           │
│     ├─ 可选: fetch full text from gutenberg.org│
│     ├─ Map-reduce: 最多 20 个 24K-char 块       │
│     │   ├─ Map: 每块挑最佳段落                  │
│     │   └─ Reduce: 从候选段落中挑唯一最佳       │
│     ├─ 硬验证: 词数范围 + 逐字匹配原文          │
│     └─ 输出: passage + context_note +          │
│     │        annotations + links               │
│     ↓                                         │
│  4. save_issue() → data/issues/2026-05-22.json│
│     mark_served() → state.db                   │
│     ↓                                         │
│  5. rebuild_site()                            │
│     └─ Jinja2 渲染 → site/index.html           │
│                      site/archive/*.html        │
│                      site/feed.xml              │
└──────────────────────────────────────────────┘
        │
        ▼
   nginx / Caddy 直接 serve site/ 目录
       （纯静态文件，无运行时依赖）
```

**关键设计决策：**

- **SQLite 是唯一状态存储**（`data/state.db`），无需 Redis/Postgres
- **Issue 不可变**：每天的 `data/issues/<date>.json` 写完后永不再改
- **静态优先**：站点生成后就是一个纯目录，任何 web server 都能 serve
- **失败安全**：pipeline 失败不会影响已发布内容，nginx 继续 serve 旧站点目录
- **非 argmax 选择**：不用"最佳"作品，用加权随机，引入偶然性（serendipity）
- **原文只选英语原创**：排除翻译作品（`book.translators` 非空即跳过）

## 项目结构

```
daily-reader/
├── daily_reader/              # 所有业务逻辑
│   ├── config.py              # 全局常量和 CurationConfig (所有 tunable)
│   ├── models.py              # Pydantic 模型 (WorkRef, Extraction, Issue…)
│   ├── http.py                # httpx 封装 (get_json, get_text)
│   ├── llm.py                 # DeepSeek chat_json (OpenAI-compatible)
│   ├── pipeline.py            # 每日 pipeline 主入口
│   ├── store.py               # Issue JSON 读写
│   ├── sources/
│   │   ├── gutenberg.py       # Gutenberg 源 (Gutendex API + gutenberg.org 全文)
│   │   └── marginalian.py     # Marginalian RSS → 嵌入引用提取
│   ├── curate/
│   │   ├── state.py           # SQLite: candidate pool + served history + 选择逻辑
│   │   └── extract.py         # LLM map-reduce 提取 + 验证
│   └── build/
│       ├── site.py            # Jinja2 生成静态站点
│       └── feed.py            # Atom feed (feedgen)
├── templates/
│   ├── base.html              # 页面骨架 (暗色/亮色, 侧栏导航)
│   └── issue.html             # 单日阅读页
├── static/
│   └── style.css              # Prussian blue 主题
├── deploy/
│   ├── Caddyfile.example      # Caddy 配置参考
│   ├── daily-reading.service.example
│   └── daily-reading.timer.example
├── tests/
│   └── test_curation.py       # 纯逻辑单元测试 (不涉及网络/LLM)
├── data/                      # 运行时数据 (gitignore)
│   ├── state.db               # SQLite
│   └── issues/*.json          # 已发布 issue
├── site/                      # 生成的静态站点 (gitignore)
├── pyproject.toml
└── Deploy-README.md           # ← 你正在读这个
```

## 本地开发

### 前置条件

- Python >= 3.12
- [uv](https://docs.astral.sh/uv/) 包管理器
- DeepSeek API key（放在 `~/ds-api.txt` 或设环境变量 `DEEPSEEK_API_KEY`）

### 首次设置

```bash
git clone … && cd daily-reader
uv sync                        # 安装所有依赖到 .venv
echo "sk-xxx" > ~/ds-api.txt   # 放 API key（gitignore 已排除）
```

### 常用命令

```bash
# 完整每日运行 (刷新池 → 选择 → 提取 → 构建站点)
uv run python -m daily_reader.pipeline run

# 仅重建站点 (不调用 LLM，从已有 issue JSON 重新渲染)
uv run python -m daily_reader.pipeline build

# 仅刷新候选池 (不提取)
uv run python -m daily_reader.pipeline pool

# 查看池子统计
uv run python -m daily_reader.pipeline stats

# 运行测试 (不涉及网络/LLM)
uv run pytest -v
```

### 本地预览站点

```bash
uv run python -m daily_reader.pipeline run    # 生成 site/
python -m http.server 8000 -d site/           # 本地浏览 http://localhost:8000
```

### 关键环境变量

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `DEEPSEEK_API_KEY` | — | API key（优先于文件） |
| `DEEPSEEK_API_KEY_FILE` | `~/ds-api.txt` | 从文件读 key |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | API 地址 |
| `DEEPSEEK_MODEL` | `deepseek-chat` | 模型名 |
| `DAILY_READER_BASE_URL` | `http://localhost:8000` | Atom feed 中使用的公开 URL |

## 部署到 Duke VCM

### 服务器信息

| 项 | 值 |
|----|-----|
| host | `vcm-52851.vm.duke.edu` |
| user | `yw731` |
| OS | Ubuntu 24.04 |
| Python | 3.12.3 |
| nginx | 1.30.1 (已运行在 80/443) |
| uv | `/usr/bin/uv` |
| 磁盘 | 25G (约 11G 可用) |
| 内存 | 4GB |

### 部署步骤

#### 1. 推送代码

```bash
# 本地执行
rsync -avz --exclude '.venv' --exclude '__pycache__' --exclude 'data' --exclude 'site' \
  ~/daily-reader/ yw731@vcm-52851.vm.duke.edu:~/daily-reader/
```

#### 2. 服务器安装依赖

```bash
ssh yw731@vcm-52851.vm.duke.edu
cd ~/daily-reader
uv sync
```

#### 3. 配置 API key

```bash
# 本地执行
scp ~/ds-api.txt yw731@vcm-52851.vm.duke.edu:~/ds-api.txt
```

或在服务器上直接创建：
```bash
echo "sk-xxx" > ~/ds-api.txt
chmod 600 ~/ds-api.txt
```

#### 4. 配置 nginx

在 `/etc/nginx/conf.d/daily-reading.conf` 中添加：

```nginx
server {
    listen 80;
    server_name _;  # 或你的域名

    root /home/yw731/daily-reader/site;
    index index.html;

    # Atom feed 正确 Content-Type
    location = /feed.xml {
        add_header Content-Type "application/atom+xml; charset=utf-8";
    }

    # 静态文件缓存（CSS 不变，可长缓存）
    location /static/ {
        expires 7d;
        add_header Cache-Control "public, immutable";
    }

    location / {
        try_files $uri $uri/ $uri.html =404;
    }

    # 安全：禁止访问隐藏文件和数据目录
    location ~ /\. { deny all; return 404; }
    location ~ /data/ { deny all; return 404; }
}
```

然后：
```bash
sudo nginx -t                     # 检查配置
sudo systemctl reload nginx       # 热重载
```

#### 5. 设置 systemd timer（每日自动运行）

```bash
mkdir -p ~/.config/systemd/user

# 复制 service 和 timer 文件
cp ~/daily-reader/deploy/daily-reading.service.example \
   ~/.config/systemd/user/daily-reading.service
cp ~/daily-reader/deploy/daily-reading.timer.example \
   ~/.config/systemd/user/daily-reading.timer

# 编辑 service 文件：确认 DEEPSEEK_API_KEY_FILE 路径、
# DAILY_READER_BASE_URL、ExecStart 中 uv 路径正确

# 启用并启动 timer
systemctl --user daemon-reload
systemctl --user enable --now daily-reading.timer

# 查看状态
systemctl --user status daily-reading.timer
systemctl --user list-timers
```

**持久化用户进程**（用户登出后 timer 继续运行）：
```bash
sudo loginctl enable-linger yw731
```

#### 6. 手动触发一次测试

```bash
cd ~/daily-reader
DEEPSEEK_API_KEY_FILE=~/ds-api.txt \
DAILY_READER_BASE_URL=http://vcm-52851.vm.duke.edu \
  ~/.local/bin/uv run python -m daily_reader.pipeline run
```

检查输出：
```bash
ls ~/daily-reader/site/index.html    # 应存在
ls ~/daily-reader/data/issues/       # 应有 JSON 文件
```

### 关键文件路径速查

| 文件 | 服务器路径 |
|------|-----------|
| 项目根目录 | `/home/yw731/daily-reader/` |
| API key | `/home/yw731/ds-api.txt` |
| nginx 配置 | `/etc/nginx/conf.d/daily-reading.conf` |
| systemd service | `~/.config/systemd/user/daily-reading.service` |
| systemd timer | `~/.config/systemd/user/daily-reading.timer` |
| 生成的站点 | `/home/yw731/daily-reader/site/` |
| Issue 存档 | `/home/yw731/daily-reader/data/issues/` |
| SQLite | `/home/yw731/daily-reader/data/state.db` |

## 日常运维

### 查看最近的 issue

```bash
ls -lt ~/daily-reader/data/issues/ | head
```

### 手动重建站点（不调 LLM）

```bash
cd ~/daily-reader
uv run python -m daily_reader.pipeline build
```

### 查看服务状态

```bash
systemctl --user status daily-reading.timer
systemctl --user status daily-reading.service   # 最后运行结果
journalctl --user -u daily-reading.service -n 50  # 最后 50 行日志
```

### 如果 pipeline 失败

- 站点不会受影响：已发布的 issue 继续 serve
- 查看日志定位问题（通常是 API key 过期或网络超时）
- 修复后手动跑一次 `pipeline run` 即可
- 也可以先手动跑 `pipeline pool` 检查网络是否正常，再跑 `pipeline run`

### 手动触发（不等到 06:30）

```bash
systemctl --user start daily-reading.service
```

## 配置调优

所有可调参数在 `daily_reader/config.py` 的 `CurationConfig` 中：

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `min_author_death_year` | 1850 | 作者卒年下限（滤除古英语） |
| `author_cooldown_days` | 30 | 同一作者最少间隔天数 |
| `passage_min_words` | 90 | 段落最低词数 |
| `passage_max_words` | 360 | 段落最高词数（含 20% buffer） |
| `chunk_chars` | 24,000 | 每块 LLM 扫描的字符数 |
| `max_chunks` | 20 | 每本书最多采样块数 |

Genre bucket 权重在 `daily_reader/curate/state.py` 的 `BUCKET_WEIGHTS` 中。

修改后 push 新代码到服务器即可，pipeline 下次运行自动生效。

## 安全问题

- **API key 永不在 repo 中**：通过 `~/ds-api.txt` 或环境变量注入
- **站点目录只读**：nginx 只需 read 权限访问 `site/`
- **数据目录不可从 web 访问**：nginx 规则拒绝 `/data/` 路径
- **无运行时后端**：站台是纯静态文件，攻击面极小

## 备注

- 这个项目最初是 DeepSeek model 在中国使用时编写的。不需要特殊网络配置。
- Marginalian 博客文章中的引用文本被包裹在 `<<QUOTE>>...<</QUOTE>>` 标记中，解析器会优先提取这些引用而非博客作者的评论。
- 如果 Gutendex 部分话题超时（服务器问题），pipeline 会优雅降级，使用已获取的话题数据继续工作。
