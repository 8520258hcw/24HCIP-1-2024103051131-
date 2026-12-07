-- ============================================================
-- 项目一：Redis 聊天室 —— MySQL 8.0 冷区建库建表脚本
-- 执行方式：mysql -u root -p < sql/schema.sql
-- 说明：MySQL 是权威持久层，唯一性由唯一索引最终裁决。
-- ============================================================

CREATE DATABASE IF NOT EXISTS `chatroom`
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_unicode_ci;
USE `chatroom`;

-- 账号表：昵称唯一约束是“最终裁决”，Redis 的 SADD 只是前置快速占位
CREATE TABLE IF NOT EXISTS `accounts` (
  `id`            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `nickname`      VARCHAR(32)     NOT NULL COMMENT '昵称，1-32字符',
  `created_at`    DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  `last_login_at` DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  `status`        TINYINT         NOT NULL DEFAULT 1 COMMENT '1=正常 0=禁用',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_accounts_nickname` (`nickname`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 消息表：幂等键唯一，归档重复写入会被静默丢弃
CREATE TABLE IF NOT EXISTS `messages` (
  `id`              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `idempotency_key` CHAR(36)        NOT NULL COMMENT '与 Redis 消息体共用同一幂等键',
  `nickname`        VARCHAR(32)     NOT NULL COMMENT '冗余存昵称，历史查询不需要 JOIN 账号表',
  `content`         VARCHAR(500)    NOT NULL,
  `sent_at`         DATETIME(3)     NOT NULL,
  `archived_at`     DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_messages_idem` (`idempotency_key`),
  KEY `idx_messages_sent_at` (`sent_at`),
  KEY `idx_messages_nickname_id` (`nickname`, `id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 审计表：登录/登出动作留痕
CREATE TABLE IF NOT EXISTS `audit_logs` (
  `id`         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `nickname`   VARCHAR(32)     NOT NULL,
  `action`     VARCHAR(16)     NOT NULL COMMENT 'login / logout',
  `source_ip`  VARCHAR(64)     NOT NULL DEFAULT '',
  `created_at` DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (`id`),
  KEY `idx_audit_nickname_time` (`nickname`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 说明：不建外键、不做跨库 JOIN。两库以 nickname 逻辑关联。
