"""
AWS Lambda：由 AWS IoT Rule 觸發，把感測資料寫入 DynamoDB (每個欄位一個 column)。

IoT Rule SQL:   SELECT * FROM 'yzu/aiot/final00/telemetry'
Lambda 環境變數: TABLE_NAME = EnvMonitorData
DynamoDB 資料表: Partition key = device_id (String), Sort key = timestamp (Number)
執行角色:        Learner Lab 請選 LabRole
"""
import json
import os
from decimal import Decimal

import boto3

table = boto3.resource("dynamodb").Table(os.environ.get("TABLE_NAME", "EnvMonitorData"))


def lambda_handler(event, context):
    print("received:", json.dumps(event))
    # DynamoDB 不接受 float，要轉成 Decimal
    item = json.loads(json.dumps(event), parse_float=Decimal)

    if "device_id" not in item or "timestamp" not in item:
        print("missing key fields, skip")
        return {"statusCode": 400, "body": "missing device_id or timestamp"}

    item["timestamp"] = int(item["timestamp"])
    item["alarm"] = int(item.get("alarm", 0))
    table.put_item(Item=item)
    return {"statusCode": 200, "body": "ok"}
