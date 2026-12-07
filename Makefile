# 大资金承接观察 · 常用命令
PYTHON ?= python3
VENV   ?= .venv
ARGS   ?=

.PHONY: help venv install install-dev test lint fmt typecheck check daily daily-no-page selftest

help:
	@echo "make venv         创建虚拟环境"
	@echo "make install-dev  安装开发依赖"
	@echo "make test         运行测试"
	@echo "make lint         ruff 检查"
	@echo "make typecheck    mypy 检查"
	@echo "make check        lint + typecheck + test"
	@echo "make daily        重算台账 + 生成产品页 + 打印摘要"
	@echo "make selftest     信号层 7 项自检"

venv:
	$(PYTHON) -m venv $(VENV)

install:
	pip install -r requirements.txt

install-dev:
	pip install -r requirements-dev.txt

test:
	$(PYTHON) -m pytest

lint:
	ruff check .

fmt:
	ruff format .

typecheck:
	mypy .

check: lint typecheck test

daily:
	$(PYTHON) scripts/daily.py $(ARGS)

daily-no-page:
	$(PYTHON) scripts/daily.py --no-page

selftest:
	$(PYTHON) -m money.signals --selftest
