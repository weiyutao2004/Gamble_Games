"""随机数生成器包装类。

为什么要有这一层？
- 统一随机源：所有游戏都通过 RNG 取随机数，将来要换成"真随机源 / 可审计RNG"只改这里。
- 可注入种子（seed）：测试时可以固定种子复现结果；生产环境 seed 为 None 时不可预测。
"""
import random

_system_random = random.SystemRandom()


class RNG:
    def __init__(self, seed=None):
        self.seed = seed
        self._rnd = _system_random if seed is None else random.Random(seed)

    def randint(self, a, b):
        """返回 [a, b] 闭区间内的随机整数"""
        return self._rnd.randint(a, b)

    def choice(self, seq):
        """从序列中随机取一个元素"""
        return self._rnd.choice(seq)

    def choices(self, population, weights=None, k=1):
        """带权重的随机抽样（老虎机符号用了非均匀概率）"""
        return self._rnd.choices(population, weights=weights, k=k)

    def shuffle(self, seq):
        """原地洗牌"""
        self._rnd.shuffle(seq)
