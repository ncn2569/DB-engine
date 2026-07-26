# Pipeline hiện tại (SQL → Physical Plan)

Tài liệu cho người thứ 2 ghép nối: mô tả từng tầng, luồng dữ liệu, và **cái đã
làm / cái còn thiếu**. Engine hiện dừng ở việc sinh ra *physical plan*; chưa có
executor và storage layer.

## Tổng quan luồng

```
SQL text
  │  Lexer.tokenize()          chuỗi ký tự → list[Token]
  ▼
Tokens
  │  Parser.parse()            token → AST (sql_ast.*)
  ▼
AST (SelectStmt)
  │  Binder.bind()             AST → BoundStmt; phân giải tên cột/bảng qua catalog
  ▼                           (gắn ColsInfo/TableInfo, kiểm tra kiểu)
BoundSelectStmt
  │  Planner.create_plan()     BoundStmt → Logical plan (cây LogicalOperator)
  ▼
Logical plan
  │  PhysicalOptimizer.optimize()   Logical → Physical plan RẺ NHẤT theo cost
  ▼
Physical plan  ← ĐÍCH hiện tại (chưa có executor tiêu thụ)
```

Điểm quan trọng: **một `ICataLogReader` phục vụ cả pipeline**. Binder dùng phần
schema (`table_exist`, `get_table_info`), optimizer dùng phần statistics
(`row_count`, `distinct_values`, `check_index`, `tuple_size`, `block_count`).

## Từng tầng

| Tầng | File | Vào → Ra | Ghi chú |
|---|---|---|---|
| Lexer | `parser/lexer.py` | `str` → `Token[]` | Keyword-sensitive; string dùng `"..."` |
| Parser | `parser/parser.py` | `Token[]` → `SelectStmt` | Recursive descent; giữ kết hợp trái |
| Binder | `parser/binder.py` | `SelectStmt` → `BoundSelectStmt` | Phân giải tên, kiểm tra kiểu, bóc subquery |
| Planner | `parser/planner.py` | `BoundSelectStmt` → `LogicalOperator` | FROM→WHERE→SELECT (group/order/limit tạm tắt) |
| Physical optimizer | `parser/physical_optimizer.py` | `LogicalOperator` → `PhysicalPlan` | DP kiểu Selinger, left-deep |

Các cấu trúc dữ liệu chính:
- `sql_ast.py` — AST thô sau parse.
- `boundnode.py` — cây sau binding (mang `ColsInfo`, kiểu dữ liệu).
- `planner.py` — logical nodes (`LogicalScan/Join/Filter/Projection/...`).
- `physicalnode.py` — physical nodes (mang `est_cost/est_cardinality/est_width/order`).
- `common/interface.py` — catalog + statistics (`n, l, f, b, V`, index).
- `common/cost_model.py` — **nơi duy nhất** chứa công thức cost.

## Physical optimizer — ý tưởng cốt lõi

DP kiểu System R, **fused**: một lần quét quyết định đồng thời thứ tự join +
toán tử vật lý + access path.

- **State:** `dp[tập_bảng][order] = plan rẻ nhất`. Việc lồng thêm chiều `order`
  (interesting order) là mấu chốt: một plan đắt hơn nhưng cho output đã sort
  không bị loại, vì order đó có thể làm merge join/ORDER BY sau rẻ đi.
- **Base case:** mỗi bảng sinh access path — sequential scan (không order) và
  index scan (order theo khóa index, chỉ sinh cho cột là khóa join & có index).
- **Quy nạp (left-deep):** ghép `tập − r` với một bảng đơn `r`, thử nested/hash/
  merge; merge tái dùng order sẵn có hoặc bọc `PhysicalSort`.
- **Prune:** giữ plan rẻ nhất *cho mỗi order*, không so cost giữa các order khác nhau.

Cost đo bằng **block I/O**, tích lũy cả cây con. Xem `cost_model.py`.

## Đã làm

- Full pipeline chạy được cho `SELECT ... FROM a JOIN b ON ... [WHERE ...]`.
- Physical optimizer: DP left-deep, 3 thuật toán join, seq/index scan, enforcer
  Sort, chọn theo cost + interesting order (đã kiểm chứng: có index → merge
  join tái dùng order; không index → hash join).
- Binder: phân giải tên **có qualifier** (`t.col`) đúng bảng; báo lỗi cột **mơ hồ**.
- `PhysicalFilter` cho WHERE (giữ nguyên order); `condition` đầy đủ gắn trên node join.

## Còn thiếu / hạn chế (theo mức ưu tiên)

1. **Executor + storage layer** — chưa có. Physical plan chưa được thực thi trên
   dữ liệu thật. `condition` trên join và `predicate` trên filter đã sẵn cho bước này.
2. **Predicate pushdown** — WHERE hiện bọc `PhysicalFilter` *trên đỉnh*, chưa đẩy
   xuống lá → số dòng vào join chưa giảm, chưa tận dụng index theo cột filter.
3. **ORDER BY cuối** — optimizer chọn plan rẻ nhất bất kể order; chưa so
   "plan đúng order" với "plan rẻ nhất + Sort cuối". Binder/planner cũng chưa
   bind ORDER BY.
4. **Alias bảng & self-join** — `bind_table` chưa bóc `Alias` (`FROM users u`),
   nên qualifier hiện chỉ nhận **tên bảng thật**, chưa nhận alias.
5. **AND/OR trong binder** — `_bind_binary` mới xử so sánh + số học; chưa bind
   `AND`/`OR`, nên WHERE nhiều mệnh đề chưa chạy. (Optimizer đã sẵn `_conjunction`
   để gộp AND khi cần.)
6. **PhysicalProjection** — chưa có; optimizer bỏ qua Projection (chưa cắt cột).
7. **GROUP BY / HAVING / LIMIT / DISTINCT** — planner để trống (đang tập trung
   FROM/JOIN/WHERE/SELECT).
8. **Ước lượng xấp xỉ** — selectivity filter dùng `1/3`, index scan bỏ qua
   clustered/không, order chỉ 1 cột, cost sort bỏ tham số buffer. Đủ để so sánh
   tương đối, chưa phải số liệu thật.
9. **Bushy join** — chỉ left-deep (chủ ý). Bỏ sót một số cây bushy tối ưu.

## Chạy demo

```
python pipeline.py        # từ thư mục d:\DB-engine
```

`pipeline.py` chạy full pipeline và in AST → logical → physical cho vài câu SQL,
gồm ca hash-vs-merge (bật/tắt index) và ca có WHERE.
