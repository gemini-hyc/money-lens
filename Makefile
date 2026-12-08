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

.PHONY: help venv install install-dev test lint fmt typecheck check check-deps daily daily-page daily-no-page weekly run-daily run-weekly selftest

help:
	@echo "make venv         创建虚拟环境"
	@echo "make install-dev  安装开发依赖"
	@echo "make test         运行测试"
	@echo "make lint         ruff 检查"
	@echo "make typecheck    mypy 检查"
	@echo "make check        lint + typecheck + test"
	@echo "make daily        重算台账 + 6–8 行 brief（默认不出 HTML）"
	@echo "make daily-page   重算台账 + 当日完整页"
	@echo "make weekly       生成上一完整周的单文件周报"
	@echo "make run-daily    无人值守壳：锁/幂等/状态/告警（日报）"
	@echo "make run-weekly   无人值守壳：锁/幂等/状态/告警（周报）"
	@echo "make daily ARGS=--date 2026-11-03  历史回放"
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

check: check-deps lint typecheck test

check-deps:
	@$(RUN_PY) -m ruff --version >/dev/null 2>&1 || { echo "缺少 ruff，请先 make install-dev"; exit 1; }
	@$(RUN_PY) -m mypy --version >/dev/null 2>&1 || { echo "缺少 mypy，请先 make install-dev"; exit 1; }
	@$(RUN_PY) -m pytest --version >/dev/null 2>&1 || { echo "缺少 pytest，请先 make install-dev"; exit 1; }

daily:
	$(RUN_PY) scripts/daily.py $(ARGS)

daily-page:
	$(RUN_PY) scripts/daily.py --page $(ARGS)

weekly:
	$(RUN_PY) scripts/weekly.py $(ARGS)

run-daily:
	$(RUN_PY) scripts/run.py --mode daily $(ARGS)

run-weekly:
	$(RUN_PY) scripts/run.py --mode weekly $(ARGS)

daily-no-page:
	$(RUN_PY) scripts/daily.py $(ARGS)

selftest:
	$(RUN_PY) -m money.signals --selftest
