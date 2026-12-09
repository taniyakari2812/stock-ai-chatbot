-- MySQL schema (SQLAlchemy creates and migrates these automatically; use this to set up manually)
CREATE DATABASE IF NOT EXISTS stockbot CHARACTER SET utf8mb4;
USE stockbot;

CREATE TABLE users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(64) NOT NULL UNIQUE,
  password_hash VARCHAR(255) DEFAULT NULL,
  risk_tolerance VARCHAR(16) DEFAULT 'moderate',
  horizon VARCHAR(16) DEFAULT 'long',
  preferred_sectors VARCHAR(255) DEFAULT '',
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE watchlist (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(64) NOT NULL,
  symbol VARCHAR(24) NOT NULL,
  added_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_watch (username, symbol), INDEX (username)
);
CREATE TABLE holdings (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(64) NOT NULL,
  symbol VARCHAR(24) NOT NULL,
  quantity DOUBLE NOT NULL,
  avg_price DOUBLE NOT NULL,
  added_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  INDEX (username)
);
CREATE TABLE chat_sessions (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(64) NOT NULL,
  title VARCHAR(140) DEFAULT 'New chat',
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  INDEX (username)
);
CREATE TABLE chat_messages (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(64) NOT NULL,
  session_id INT DEFAULT NULL,
  role VARCHAR(16) NOT NULL,
  content TEXT NOT NULL,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  INDEX (username),
  INDEX (session_id)
);
