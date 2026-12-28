# Captures recorded but not kept

Each capture below returned exactly the same song list as the capture named under *Same songs as*, so its bytes are not stored. It is still recorded in `sources.json` (timestamp, size, SHA-256) and counted by the merge (`first_seen`, `last_seen`, `seen_in`). What differs from the kept capture is only the server clock (`now`) and the JSONP callback name, listed here. To get the bytes back, fetch the capture again from the Internet Archive (`fetch-catalog --keep-all`) and compare its SHA-256 with the one here.

| Capture | Archive timestamp | Bytes | SHA-256 | Same songs as | Differences from it |
|---|---|---|---|---|---|
| en-20130602221924 | 20130602221924 | 738460 | `d7671552ae8ad3742fc6c49f3636734c753e489861646d3795560cea316dafb1` | en-20130602221922 | none: the bytes are identical |
| en-20130622034452 | 20130622034452 | 738460 | `d0e41aaa525484843a3365438b6ed400df6c681f13417fe2d15468bc518ea137` | en-20130602221922 | now 1371870956 vs 1370206273; callback jsonp1371872684677 vs jsonp1370211545142 |
| en-20130622034454 | 20130622034454 | 738460 | `124ab90265eb412f7456a74ace588ecb9454f65c2965b653af7496ade42c6f76` | en-20130602221922 | now 1371870958 vs 1370206273; callback jsonp1371872684677 vs jsonp1370211545142 |
| en-20141226223837 | 20141226223837 | 738460 | `0bb7e52665a1ba21c5802795795260b46de933a27fe2aacbaded4b72d191cc11` | en-20130602221922 | now 1419626739 vs 1370206273; callback jsonp1419633514170 vs jsonp1370211545142 |
| en-20141226230646 | 20141226230646 | 738460 | `97d4fd3acc32e3897ec85c28b56fb14baf71acd032ec7a2151ee5f4eba318143` | en-20130602221922 | now 1419628428 vs 1370206273; callback jsonp1419635198504 vs jsonp1370211545142 |
