# 规则和回归索引

## 功能模块

| 模块 | 使用者动作 | 入口 | 核心文件 | 回归测试 |
|---|---|---|---|---|
| M1 packing_dictionary | 组合词条按业务域和有效期解析，再沿别名展开。 | `packing_dictionary.service` | `src/cratefit/packing_dictionary/rewrite.py` `src/cratefit/packing_dictionary/contracts.py` | `tests/test_packing_dictionary.py` |
| M2 crate_stock | 维护倒排索引，并把业务域的独立召回与词语召回做秩融合。 | `crate_stock.service` | `src/cratefit/crate_stock/retrieval.py` `src/cratefit/crate_stock/contracts.py` | `tests/test_crate_stock.py` |
| M3 depot_routes | 库点间搬运距离和上门回路约束 | `depot_routes.service` | `src/cratefit/depot_routes/transitions.py` `src/cratefit/depot_routes/contracts.py` | `tests/test_depot_routes.py` |
| M4 cavity_fit | 比较内腔安全余量并限制可翻转货物 | `cavity_fit.service` | `src/cratefit/cavity_fit/decisions.py` `src/cratefit/cavity_fit/contracts.py` | `tests/test_cavity_fit.py` |
| M5 handling_flags | 需要吊架或防倾标识时检验物料版本 | `handling_flags.service` | `src/cratefit/handling_flags/decisions.py` `src/cratefit/handling_flags/contracts.py` | `tests/test_handling_flags.py` |
| M6 crate_hold | 待复检的防震箱禁止租配 | `crate_hold.service` | `src/cratefit/crate_hold/decisions.py` `src/cratefit/crate_hold/contracts.py` | `tests/test_crate_hold.py` |
| M7 crate_quote | 按交付门槛生成业务动作，附参考数据和诊断。 | `crate_quote.service` | `src/cratefit/crate_quote/publication.py` `src/cratefit/crate_quote/contracts.py` | `tests/test_crate_quote.py` |

## 边界回归

| 编号 | 业务边界 | 处理位置 | 测试 |
|---|---|---|---|
| TRAP-54 | 更新词条后下一次检索使用新展开。 | `src/cratefit/packing_dictionary/rewrite.py` | `tests/test_packing_dictionary.py::TestBusinessRules::test_replacement_drops_previous_expansion` |
| TRAP-50 | 两个召回通道用名次合并，重复候选未重复占位。 | `src/cratefit/crate_stock/retrieval.py` | `tests/test_crate_stock.py::TestBusinessRules::test_reciprocal_ranking` |
| TRAP-42 | 未来版本及撤回记录被排除。 | `src/cratefit/crate_stock/retrieval.py` | `tests/test_crate_stock.py::TestBusinessRules::test_visibility_clock` |
| TRAP-43 | 没有可交付候选时给出空动作和原因。 | `src/cratefit/crate_quote/publication.py` | `tests/test_crate_quote.py::TestBusinessRules::test_empty_decision` |
| TRAP-53 | 同条业务记录重放时其他写请求不会改写结果；重排在预期版本中确定。 | `src/cratefit/desk.py` | `tests/test_release_lifecycle.py::TestReleaseLifecycle::test_request_does_not_inherit_previous_candidates` |
| TRAP-26 | 两个调用方不能用同一旧版本各自推进发布。 | `src/cratefit/desk.py` | `tests/test_release_lifecycle.py::TestReleaseLifecycle::test_stale_revision_does_not_publish` |
| TRAP-14 | 同一批内重复业务键被一并隔离。 | `src/cratefit/packing_dictionary/service.py` | `tests/test_packing_dictionary.py::TestBusinessRules::test_reject_duplicate_references` |
| TRAP-20 | 存在环时只保留已经确定的最短合法路径。 | `src/cratefit/depot_routes/transitions.py` | `tests/test_depot_routes.py::TestBusinessRules::test_transfer_cycle` |
| TRAP-61 | 批量召回保留部分现货箱型，按可覆盖比例计分。 | `src/cratefit/crate_stock/retrieval.py` | `tests/test_crate_stock.py::TestBusinessRules::test_partial_stock_stays_recalled_for_mixed_plan` |
| TRAP-62 | 混装方案按租金加换工装成本与单款直供比较。 | `src/cratefit/crate_quote/publication.py` | `tests/test_crate_quote.py::TestBatchAllocation::test_changeover_fee_prefers_single_type` |
| TRAP-63 | 整单租金以分精确核算，超预算一分钱也拒签。 | `src/cratefit/crate_quote/publication.py` | `tests/test_crate_quote.py::TestBatchAllocation::test_over_budget_refuses_issuance_exact_to_cent` |
| TRAP-64 | 合格库存不足整批停签，回执留空并报缺几件。 | `src/cratefit/crate_quote/publication.py` | `tests/test_crate_quote.py::TestBatchAllocation::test_shortage_stops_issuance_and_reports_gap` |
