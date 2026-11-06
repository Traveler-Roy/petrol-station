"""Financial rule identities are independent of packaging and schema versions.

Do not label the legacy order-based calculator as the accepted pump-based rule.
Switch GENERATED_FINANCIAL_RULE_VERSION only with the verified calculator.
"""

LEGACY_FINANCIAL_RULE_VERSION = "orders-v1"
TARGET_FINANCIAL_RULE_VERSION = "pump-settlement-v4-linked-pumps"
GENERATED_FINANCIAL_RULE_VERSION = TARGET_FINANCIAL_RULE_VERSION
