# 大资金承接观察 · 常用命令
PYTHON ?= python3
VENV   ?= .venv
ARGS   ?=

# 有 .venv 就用它，否则退回系统 python3。
# 这样 `make venv && make install-dev` 之后直接 `make daily` 就生效，
# 不用每次手写 PYTHON=.venv/bin/python（新机器最常见的卡点）。
VENV_PY := $(wildcard $(VENV)/bin/python)
ifeq ($(VENV_PY),)
RUN_PY  := $(PYTHON)
else
RUN_PY  := $(VENV_PY)
endif

.PHONY: help venv install install-dev test lint fmt typecheck check daily daily-no-page selftest

help:
	@echo "make venv         创建虚拟环境"
	@echo "make install-dev  安装开发依赖"
	@echo "make test         运行测试"
	@echo "make lint         ruff 检查"
	@echo "make typecheck    mypy 检查"
	@echo "make check        lint + typecheck + test"
	@echo "make daily        重算台账 + 生成产品页 + 打印摘要"
	@echo "make daily ARGS=--inline   页面内联成单文件（约 1.1MB）"
	@echo "make daily ARGS='--date 2026-11-03'  历史回放"
	@echo "make selftest     信号层 7 项自检"
	@echo ""
	@echo "当前解释器: $(RUN_PY)"

venv:
	$(PYTHON) -m venv $(VENV)

install:
	$(RUN_PY) -m pip install -r requirements.txt

install-dev:
	$(RUN_PY) -m pip install -r requirements-dev.txt

test:
	$(RUN_PY) -m pytest

lint:
	$(RUN_PY) -m ruff check .

fmt:
	$(RUN_PY) -m ruff format .

typecheck:
	$(RUN_PY) -m mypy .

check: lint typecheck test

daily:
	$(RUN_PY) scripts/daily.py $(ARGS)

daily-no-page:
	$(RUN_PY) scripts/daily.py --no-page

selftest:
	$(RUN_PY) -m money.signals --selftest
