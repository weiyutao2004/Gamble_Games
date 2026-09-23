"""概率学研究模块。

提供「概率论与胜率」的解析计算与蒙特卡洛模拟：
- house_edge(topic)：各下注项的精确期望值 / 庄家优势（解析解）
- gamblers_ruin()：赌徒破产问题的破产概率与期望对局数
- simulate()：对具体开盘选项做蒙特卡洛模拟并给出误差与收敛点
"""
from .core import house_table, gamblers_ruin, simulate, strategy_compare, streaks, videopoker_analysis

__all__ = ["house_table", "gamblers_ruin", "simulate", "strategy_compare", "streaks", "videopoker_analysis"]