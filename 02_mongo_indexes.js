// =============================================================
// 项目二：员工信息管理系统 —— MongoDB 派生库集合与索引脚本
// 架构约束：派生库只读（业务页面不得直接写入）；仅投影器 Worker 写。
// 执行：mongosh "mongodb://127.0.0.1:27017/hr_readmodel" --file sql/02_mongo_indexes.js
// =============================================================

db = db.getSiblingDB('hr_readmodel');

// ---------- 1. 员工宽表：列表、详情与聚合 ----------
db.createCollection('employee_wide');
// 工号唯一（幂等投影：以工号为过滤条件做覆盖，重复投递结果不变）
db.employee_wide.createIndex({ emp_no: 1 }, { unique: true, name: 'uk_emp_no' });
// 部门 + 删除标记复合（部门筛选 + 默认过滤未删除）
db.employee_wide.createIndex({ dept_id: 1, deleted: 1 }, { name: 'idx_dept_deleted' });
// 姓名普通索引（检索）
db.employee_wide.createIndex({ name: 1 }, { name: 'idx_name' });
// 入职时间（区间筛选 + 排序）
db.employee_wide.createIndex({ hire_date: 1 }, { name: 'idx_hire_date' });

// ---------- 2. 部门统计：报表秒开（物化结果） ----------
db.createCollection('dept_stats');
db.dept_stats.createIndex({ dept_id: 1 }, { unique: true, name: 'uk_dept_id' });

// ---------- 3. 操作日志：审计追溯，时间上建 TTL 索引 ----------
db.createCollection('op_log');
db.op_log.createIndex({ ts: 1 }, { expireAfterSeconds: 7776000, name: 'ttl_ts' }); // 90 天
db.op_log.createIndex({ emp_no: 1, ts: -1 }, { name: 'idx_emp_ts' });

// ---------- 4. 工号计数器：仅用于工号生成方案对比实验，不作生产来源 ----------
db.createCollection('emp_no_counter');
db.emp_no_counter.insertOne({ _id: 'EMP', current_max: 0, note: '对比实验用，生产工号由 MySQL 序列表生成' });

print('MongoDB 集合与索引创建完成：employee_wide / dept_stats / op_log / emp_no_counter');
