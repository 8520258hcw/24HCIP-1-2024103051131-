-- =============================================================
-- 项目二：员工信息管理系统 —— MySQL 权威库建表脚本
-- 架构约束：MySQL 负责写入、事务、约束与薪资流水（权威库）
-- 执行：mysql -u root -p --default-character-set=utf8mb4 < sql/01_mysql_schema.sql
-- （Windows 下务必带 --default-character-set=utf8mb4，否则中文注释/数据会乱码）
-- =============================================================

CREATE DATABASE IF NOT EXISTS hr_authority
  DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE hr_authority;
-- 允许重复执行：先关闭外键检查再删表
SET FOREIGN_KEY_CHECKS = 0;

-- ---------- 部门表：部门名称唯一 ----------
DROP TABLE IF EXISTS department;
CREATE TABLE department (
  dept_id     INT          NOT NULL AUTO_INCREMENT COMMENT '部门标识',
  dept_name   VARCHAR(64)  NOT NULL COMMENT '部门名称',
  manager     VARCHAR(32)  DEFAULT NULL COMMENT '负责人',
  created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (dept_id),
  UNIQUE KEY uk_dept_name (dept_name)          -- 必须建立的约束：部门名称唯一
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='部门表';

-- ---------- 工号序列表：工号由权威库生成（A4） ----------
-- 行锁 SELECT ... FOR UPDATE 保证并发下不重号；不在派生库取号。
DROP TABLE IF EXISTS emp_no_seq;
CREATE TABLE emp_no_seq (
  seq_name  VARCHAR(16) NOT NULL,
  next_val  BIGINT      NOT NULL,
  PRIMARY KEY (seq_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='工号序列表';
INSERT INTO emp_no_seq(seq_name, next_val) VALUES ('EMP', 10000);

-- ---------- 员工表：主键为工号、部门外键、部门+状态复合索引 ----------
DROP TABLE IF EXISTS employee;
CREATE TABLE employee (
  emp_no      CHAR(8)      NOT NULL COMMENT '工号（权威库生成，如 E0001001）',
  name        VARCHAR(32)  NOT NULL COMMENT '姓名',
  dept_id     INT          NOT NULL COMMENT '部门',
  salary      DECIMAL(12,2) NOT NULL COMMENT '当前薪资',
  hire_date   DATE         NOT NULL COMMENT '入职时间',
  status      TINYINT      NOT NULL DEFAULT 1 COMMENT '在职状态：1在职 0离职',
  deleted     TINYINT      NOT NULL DEFAULT 0 COMMENT '软删除标记：0正常 1已删除',
  version     INT          NOT NULL DEFAULT 1 COMMENT '乐观锁版本号（防并发覆盖）',
  updated_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (emp_no),                          -- 必须建立的约束：主键为工号
  KEY idx_dept_status (dept_id, status),         -- 必须建立的约束：部门+状态复合索引
  CONSTRAINT fk_emp_dept FOREIGN KEY (dept_id) REFERENCES department(dept_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='员工主档表';

-- ---------- 薪资流水表：工号+时间复合索引 ----------
DROP TABLE IF EXISTS salary_log;
CREATE TABLE salary_log (
  log_id        BIGINT       NOT NULL AUTO_INCREMENT COMMENT '流水号',
  emp_no        CHAR(8)      NOT NULL COMMENT '工号',
  before_salary DECIMAL(12,2) DEFAULT NULL COMMENT '变更前薪资',
  after_salary  DECIMAL(12,2) NOT NULL COMMENT '变更后薪资',
  changed_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '变更时间',
  operator      VARCHAR(32)  NOT NULL COMMENT '操作人',
  PRIMARY KEY (log_id),
  KEY idx_emp_time (emp_no, changed_at)          -- 必须建立的约束：工号+时间复合索引
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='薪资流水表';

-- ---------- 事件表（Outbox）：状态+事件号复合索引 ----------
DROP TABLE IF EXISTS outbox_event;
CREATE TABLE outbox_event (
  event_id     BIGINT       NOT NULL AUTO_INCREMENT COMMENT '事件号',
  aggregate_id CHAR(8)      NOT NULL COMMENT '聚合标识（工号）',
  event_type   VARCHAR(32)  NOT NULL COMMENT '事件类型：EMPLOYEE_CREATED/UPDATED/DELETED/RESTORED/RESIGNED',
  payload      JSON         NOT NULL COMMENT '事件负载（员工快照，便于幂等投影）',
  status       TINYINT      NOT NULL DEFAULT 0 COMMENT '0待投递 1已投递 2失败告警',
  retry_count  INT          NOT NULL DEFAULT 0 COMMENT '重试次数',
  last_error   VARCHAR(512) DEFAULT NULL COMMENT '最近错误',
  created_at   DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '事件创建时间（毫秒精度，用于延迟统计）',
  sent_at      DATETIME(3)  DEFAULT NULL COMMENT '投递完成时间（毫秒精度，用于计算同步延迟）',
  PRIMARY KEY (event_id),
  KEY idx_status_event (status, event_id)        -- 必须建立的约束：状态+事件号复合索引
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='事务性发件箱（Outbox）';

-- ---------- 初始部门数据 ----------
INSERT INTO department(dept_name, manager) VALUES
  ('技术部', '张三'), ('人力资源部', '李四'), ('财务部', '王五'), ('市场部', '赵六');

SET FOREIGN_KEY_CHECKS = 1;
