# The primary control is always the next possible action

A screen has one control that carries the weight: the filled button at the end of the flow. When
something blocks the flow, there are three things you can do to it, and two of them lie.

- **Disable it.** The action moves somewhere else, and the cashier has to find it. This is the
  complaint that produced this rule: a dead Pay above a sentence that said the drawer was closed,
  with the control that opens the drawer in a card further up the page.
- **Keep the label and change the action.** Worse. A button labelled "pay" that opens a drawer
  teaches the operator that the biggest control does something its label does not say, and on a
  till that is the control that commits money.
- **Change the label and the action together.** This is the rule.

## The rule

The primary control is always the next possible action, and its label always names it. When the
blocking step is cleared the same control, in the same place, at the same weight, becomes the
action it was standing in for. The cashier never works out why the big button did something
unexpected, because it never does anything it does not say.

Where the block is one step deep and clearable by the person standing there, the primary control
performs that step. Where it is not clearable there - an unactivated device, a missing credential -
the primary control stays disabled and the reason is stated, because a button that cannot help is
not the next possible action.

## Why it is worth a rule

Every page in this product has a state where the apparent primary action is blocked by one
clearable step: a shift to open, a customer to attach, a prescription to link. Without the rule each
page invents its own answer - a disabled button with a link, a banner with an action, a toast - and
an operator who works two screens learns two behaviours for the same situation. With the rule there
is one answer, in one place, and the next page gets it by following the rule rather than by deciding
again.
