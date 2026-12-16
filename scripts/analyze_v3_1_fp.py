"""Analyze local JPEGs with the optional V3.1-FP policy, using the frozen forest."""
import argparse
import json
from pathlib import Path

from v3_1_experiment import MODEL,sha256_file,load,write_json
from v3_1_fp_study import RULE_SOURCE,SEAL,values
from forensic_support.v3_1_fp import alert_level,decision


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('images',nargs='+',type=Path)
    cli.add_argument('--json',type=Path)
    args=cli.parse_args()
    images=list(dict.fromkeys(path.resolve() for path in args.images))
    if args.json and (args.json.suffix.lower()!='.json' or args.json.resolve() in images):
        cli.error('Chọn đường dẫn JSON riêng cho báo cáo.')
    seal=load(SEAL)
    if sha256_file(MODEL)!=seal['model_sha256'] or sha256_file(RULE_SOURCE)!=seal['schema_sha256']:
        raise SystemExit('SHA-256 của mô hình hoặc luật không khớp biên nhận.')
    manifest=[{'image_id':path.name,'relative_path':str(path),'current_sha256':sha256_file(path)} for path in images]
    model,statistical,evidence,_,_,proof=values(manifest)
    output=[]
    for path,score,observation,hashes in zip(images,statistical,evidence,proof):
        output.append({'image':str(path),'score':float(score),'threshold':seal['threshold'],
                       'alert':bool(decision(seal['policy'],float(score),seal['threshold'],observation)),
                       'alert_level':alert_level(observation,score,seal['threshold']),
                       'rule_evidence':observation,'sha256':hashes})
    result={'version':seal['version'],'policy':seal['policy'],'results':output}
    if args.json:
        write_json(args.json,result)
    else:
        print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    main()

