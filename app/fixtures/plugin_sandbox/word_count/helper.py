"""word_count 的同目录 helper：验证插件目录内模块可被 import（只读）。"""


def summarize(text):
    words = text.split()
    unique = {word.strip(".,;:!?").lower() for word in words}
    return {"words": len(words), "chars": len(text), "unique": len(unique)}
