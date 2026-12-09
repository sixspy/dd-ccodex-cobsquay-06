# cobsquay（44）

**所属领域**：系统与存储  
**子方向**：畸形字节流对抗编解码 · 港口吊具遥测  
**帧机理**：COBS + SLIP 字节填充（`END=0xC0`，`ESC=0xDB`，非嵌套 TLV）

## 功能页

登录、吊次遥测投喂、填充帧沙箱、正式吊次册、拒帧廊、线速稳定板。

默认值班账号：`quay01` / `quay01`。

## 刀6 · COBS码点越界禁解析（已实防）

当班口径**乙路径**（`refuse_draft_then_write_once`，常量固化不改口）：

- 距离码跳出合法档 1..254 → 解析立刻停住，越界码点只进拒帧廊草稿；
- 正式吊次册在距离码回到合法档之前零增（吊重栏空着），回档后一次写入；
- 旧的越界码点不得跟着进册；同一投喂至多入册一行（`ux_formal_feed`）；
- 判帧结论（`cobsquay/stuffing/verdict.py`）一源供三面：码点越界面、
  吊重空洞面、齐套灯面——越档解析在线速稳定板上只许是未齐套。

复现样本：`QY-COBS-OOB-06`（北岸干线，第二距离码 `0xFF` 越档）。
验证：`pytest tests/test_cut06_cobs_oob.py -q`。

## 本地开发

```bash
cd projects/44-cobsquay
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
set COBSQUAY_DB=data/cobsquay.sqlite
set PYTHONPATH=backend
.venv\Scripts\uvicorn cobsquay.app:app --reload --port 14811
```

浏览器访问：<http://127.0.0.1:14816/>

## 容器一键起

```bash
docker compose up -d --build
```

服务映射端口 **14811**，SQLite 卷挂载至 `/app/data/cobsquay.sqlite`。

## 测试

```bash
set PYTHONPATH=backend
pytest -q
python scripts/count_loc.py
```

## 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `COBSQUAY_DB` | `data/cobsquay.sqlite` | SQLite 路径 |
| `COBSQUAY_SESSION_SECRET` | 开发缺省值 | 登录令牌 HMAC 密钥 |

十五刀说明见 [CUTS.md](./CUTS.md)。