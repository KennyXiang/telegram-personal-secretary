-- Follow-up kinds are stored as language-neutral keys.
UPDATE tracks SET kind='general' WHERE kind='一般';
UPDATE tracks SET kind='subscription' WHERE kind='订阅';
UPDATE tracks SET kind='delivery' WHERE kind='物流';
UPDATE tracks SET kind='refund' WHERE kind='退款';
UPDATE tracks SET kind='document' WHERE kind='证件';
UPDATE tracks SET kind='anniversary' WHERE kind='纪念日';
UPDATE tracks SET kind='birthday' WHERE kind='生日';
UPDATE tracks SET kind='application' WHERE kind='申请';
