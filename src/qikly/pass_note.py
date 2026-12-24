"""
One sentence that goes under a passing run, saying what the pass does and does not show.

A passing step-3 run reports "N tests passed". qikly cannot know how many distinct inputs
those tests tried, or whether anyone drew them at random: the generated tests check examples
that were chosen. A bound such as "below 3/n at 95%" is only valid for independent random
draws, so none is printed here. The sentence says what the count is, and what it is not.
"""

PASS_NOTE = (
    "These tests check chosen examples. A pass shows the code passed those checks; it does "
    "not bound the failure rate on other inputs, and it does not show the code is correct."
)
