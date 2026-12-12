import lesson_math
import grading

score = lesson_math.percentage(correct=2, total=3)
print(score, grading.passed(score))
