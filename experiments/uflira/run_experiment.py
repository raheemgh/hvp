#!/usr/bin/env python3
"""uf_pyramid.py — التجربة الأخيرة: «هرم» مقابل أقوى عضو وحده، على اختبار Gemini (محلل QF_UFLIRA بلغة TypeScript).
يُشغَّل من داخل ~/hp/hvp-hp. يحاكي فكرة الهرم ولا يستعمل شيفرة HVP (عدا عميل النداء وسقوف الإنفاق).

القواعد (مجمَّدة قبل أي تشغيل):
 * المحاولة الأولى: haiku و luna و ember، كلٌّ بنص الاختبار الأصلي كما هو.
 * المعلومة المرئية للإصلاح: أخطاء tsc الصارم والفحوص الثمانية الإضافية فقط. مصحّح المئة نقطة لا يدخل أي طلب.
 * الهرم: أفضل محاولة بالمعلومة المرئية، ثم إصلاحان من العضوين الآخرين. يُقبل الإصلاح إن تحسّنت المعلومة المرئية فقط.
 * المقابل: العضو صاحب أعلى درجة مخفية في المحاولة الأولى (اختيار منحاز ضد الهرم عمداً)، ثم 4 إصلاحات بنفسه.
 * لكل طرف 5 نداءات على الأكثر. يتوقف الطرف مبكراً إن نجحت كل الفحوص المرئية.
 * إن نالت المحاولة الأولى للمقابل 90 أو أكثر: لا هامش، نتوقف.
 * يفوز الهرم إن كانت درجته المخفية النهائية أعلى من المقابل بـ 20 نقطة أو أكثر، وإلا نجمّد بلا جولة أخرى.
 * مهمة واحدة وتشغيل واحد: إشارة لا برهان.

الأوامر:  selftest (مجاني: يصحّح الحل المرجعي ويجب أن ينال 100)  |  run (مدفوع بسقفين إلزاميين، يستأنف ولا يدفع مرتين)
"""
from __future__ import annotations

import argparse
import base64
import copy
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

MEMBERS = ["haiku", "luna", "ember"]
WIN_MARGIN, NO_ROOM, TEST_TIMEOUT_S = 20, 90, 20

BLOBS = {
    "prompt": (
        "c-oy>+j1Mn5q-y3v`Q=yfB^6!If_YwE}9Y(m30d*aV4Ux8SD<oH5a?<on49$#i~5`!5@&<yyY=pkx$W=<aE#M1rR0MQI*KuxphzX>Fe??9cz2BMNem0Y-T1YNYh_U9!(<?lKRWR+mnN5"
        "PY?GL9X&s$qcpxWIdz{$SD1a86y^-C_vp~*nD+9hIG>p!3g|waBoSuwEH?#K9+XK?L}_9%^P~*oC^R}D6-Jk8P0i9!VO$mITkOF=WaR;4FVbYVpC*^)iuTjlBuX@&f{A^T7mmdPonL56"
        "uktjV+FqyAzK4yHv)ByCns_=4(xlK)f-T4M%p3)IlobTpWo)Rc%4r<sdQ@1|qj$Im_51Hlo>DZ+(!8*wlaOS<T;W;?t{a-nB%w)y$k=|Ly0*X?orm<~h|c14qGL;G63@3teH)!YR%$@%"
        "xz704k>NK}1f$-l)A`PrjEZwZK^o#m%(7v6;5dk^AqzGNyv?RyMNi^6O(U?xY(@!Rv!aaKn3&SC$V#l&8Flq#8ifR%O;XF}&sZ|xE2rFqC3ZnhlQfE<saO|=xfu?JozC66v@xP5S2`%@"
        "RXK^F)4f+uJDn$2EDq8!$V`RjX&T4rI|zEK(@{zlwqx8H(f?Ejh7NT>*Bt^$9kN6yDQ8<WiO#TOyFCtR*5kCc27q1aJOYnfJVm>-o($+L2)iF}!iND5_GmmF(+0+!x-4D0<9Vr^w~^3I"
        "=cZG!HT6)WTo>IIBeMFN>aDlMTniJSnd&kwgaf9ujce!WJ4;XU9CD1NZU$VeCpDD<5QDYgX-um)Z<RjKD()GtZZEDmHu;Rk5W)vAei0?%7Og_>wpiV!OC6U+7{Lt|RzNJ6PxK7aw#Xs<"
        "ZJ;EFoP_2L^9{z*SyaIM)+`p{v|M&jX^mjZMz#PN;`sm?u$h6X`3&khhR3_2LN;(=1dDzuBf#cPZ;=@thG0hLXLd`j^ZE@KX#WE<W|kFmK5~6=uPrCo8=Gn2_HI)iot^ua<y$A_%n`bM"
        "+6Fo{Sa9KW*IL-{A&8FQ1|W?Y)EZ^Lw(}~JIb#A(Fm6!+8^^^W4S1}#7i}iCDXcIfWI*Fv7@%pnxk`%I8(B{%fn#%k^^-NhaFHNP`u`><&Mp02<eU#)y+wG9E@v8cj~|d*Ow%|`^Db8R"
        "=;JTH(8r(uy#$Ud!)eo`!RZoEaA3I*D{2ExIn;do`CmU=&~TR@7Eg`}RyHnzmxDBiGBukfo4k{giLI&buw-?9{j%Xr(ll=Dj^9|EOE8;!YJ8snHLXQhQCeC7hh5u@U$SU6ZJR0b(kyOI"
        "^DpmS*gi!hTH24O79(ucrdP|)Ti<86j;7P!y~X}Ip!j}pS5sbdJBorCqbSYrI2KoW$Nk!IKi$i&`#JvY4rTK83m~dr9ggbzHBf3I+;a)M9OD=?(8{3+(mdR8@EBB3+U016nDglZIILZX"
        "HU^-d6P#3ZX`G*@F2cSKBJ7_fP|@>~qhp#F#3OOXYsf&pGe``;rN(X5%Jnq4>8@Nuq&VA-W;*NUjD~zvg)0QcZ+Kxo0!ufFwwjkUe!#jL)f@eoMoD*du-d!nDeA9**fjaf1zKUYk&R2x"
        "IAIe3RZiFBzkZ0=>i)S2E)I?57+l#ad{<Fg_W7EzC3(-5*TT*6nlf>#K&rOb*KgpIgfWEt7KbhE2C=r5P9!h%c`x&ymG-=g^nep9R%e!G^{aq+DLDWe!G$wMtj3Wb(~b3n8LsX<b=ayw"
        "_NDW}(nTy&fke*Yj1DLUvlxU!l0eS5SqS}LAYf@S!!5CHSL5F!qujH$1hbs1cXji;h4enx^POv2;C=fO-sxs{`Scr344cGqvq~(Vw*$!$o)SD-loPK0@L~DTr5%#E^8UMi_g+4Uid^UO"
        ";j7#PF0wWyNC)Zb9<o%Rc><^nD2p!B0>6<pCkBcY%;5cTlxF8lIWdwGyE<hc3AnE<T9C!FEjWWhec*D5D!FfR2VFD4WkHg1jMSo)45n1v>EZrj<qCMmK2wxAmnCvEOgdp3j-&S&>Z&U5"
        "<*MQK%vUw3uUb#mFn}x`GCqQW0yad*562bo_c(8d586eMBhi&JQjD6>*=Rs3>$F2x_`k9K!}ajt`pt@C$uWpJgX<BF(VlTD1dz5*O!3ZuPqnT@Y%BEvJ$Vn2awG=wF>ApbNeU$K>{U(n"
        "Tf=FarH!w@`ih$Qo+Az~GUKw(*G2Js)Oj#sta(qVfNcc|uvTc#m2S$V!s0R&YjO@VC?Y$Z^U+E)&u-4XW}|qcoHISwFecSFM>V3yax8D+N=Hn|(UUw{Xe}EZD#ajAt*xxn8N8If-jbD="
        "vKl!oS2gs@j0KeDtRqP>Sx=Ju@q;go@#JgcUgzNm5M0ju{8pHd-^&PGq{}`;g}z=<+oTX76oaQq@2NnM%P9~G9nY<VlB-P!6O)lIHU|`q%&6u|5<%75f<vJp_W*t>jns8hDZG)1GC9;l"
        "A@xak<sE=?4>i4TT)ivWd+``IQ~>38aS90i5PsmRv4iXPQH<glce;ZsDe6W^5SJk<1O<Z@Ex1cE7Mr0^!4e&#a46h0fRj_*;iDdNMi0Q{@WFs&0Q6;GlLhuj=DWiOJzlaophq(A2R3*~"
        "eTpA!pW}x%fq<`AhhDi(bp8I;E%`Nl{Kr2zOa6)TB(DnvHMdcH!E$2Z?$8B<xuGiis?Hy7tZfR%8|)zdAf($`W72gdR-*#icYdy-+ijZ&T-gg2D7T9K`=9n{Gy@)Ob56fsxeMs3au~(C"
        "R4Ne@l%f+)12*vD<uOjk89b$PU<}0+K04DdrvQN_ua>hK#g<NzNm?c$n7K#KK-diTQ!_;%iMSn9S=uvK{2dr=qe%qEIPW|f(J>pii}K=k`u)c9z%GIdaKiZU&d|vOH+%<naicV;F<<cz"
        "B~u|0H#)O(RNOOLHJFkVJEg<Hi)3Hpj5n`v+UA@Qwc<9cTn%VWr!c}(hR9@c{r8)dZI1l)x#tiW86BL1B$t~Z3y#Gnk@Os~>`(iTX@lmbV3!u<RVf^_x@*vuq)dR8<4i)uN{i@#YzZ1T"
        "ZsiJCV<tD>(`n2CVzy=A9iwoiGO<6GP)E>GM?3Cj95Ux?%v*JpN(>xIHa2gF>2#}?`vfG5X#Bvi5z;#NFyusq2fw1`<LQzrigOJ;LTc)0?^rEe^$;O&QX<Bmytri+f@o{&zNfh91u<-m"
        "t@|;&otZByv|`k?Sk+V42vyu+RjzE$b;LcqiuBde3Cm|5V&n?4nh%Hr{G0<k7PtzKP78BYT#LSiwl}2Po45Dc4Ov)BiU8d1%XVA+;$G*E>|zc|Bw^Tb2G5e98rY9hTjoam9H&)7aq8>t"
        "mvhjTiQe85Xl_0IVY92*ooO%H=?@Q<2Ke<9=+d9NErM4aDx5)o+W+C8h<GQwcUPue??k8F&9#R;7TDJkhofPL*ctfU>dDE00#LXNmGV;~^uAjm<vQstW8?VTFwta=;LIYV)5!t*^iq=F"
        "0l%?Vvej%mw_9sHe$q-`^NGP)ol>+!txyDGMvCD&c0U*8<m{8kpFF25PcwbyyJc0<CwJxJ-0eJk`+bH=;Gk0Zzxp7^LnmjF(=!s_w~|(~(K$pbX36=L<PLEEcmRteTOo~N$z_L;4a7qG"
        "eLVgskhuiXsFeU0X)DNl#(+G2Hk>0_uxaSOH(sw_Hrp>(4sGk7LEE-Vjc+k|f5MXEsz_elpN|{z>%H+to0rWtFArM0+@E&mj-iL2H+HY7eUv2u@RSrjS~wkX391?Q;MRFZS2MB3IEj=i"
        "-(g#r_gt<Zxh{02V;H<3R9(?7vNFCD|5i?GP01q_yQJSfm+^)eG#-Pi(C92-^&(hcPTF&#N_FLtH&>PGYCa4(mY@4FuQlG3`^tYdf@6EirOnKVU_Z@`?QE<|iqu>jV1qSq@yHT*(r(l!"
        "ZVKXZC@N682EIz@x@x4AFG<F_P@eRhDOL$L*wb02#LTICVdmVb*GZaiG8oT&QG_K%@*iK!sHTIzEIxPqOkbGA){-yV7czat=^qSuV}o!08HvI4GdS?!v%|eAF0wejhY2%*MJjdmv*6{L"
        "u0l^><G<693TC)Es-T&#<5IlxC9k=~H{f>PKpK4flYfj?Z*X=0VUKf6{))u40N1r@$Z`hzjYHvLT*;?JjM+P0_Vs?AW$6!`OB~Q|sl*1HfT=rU@u{T5xVWg7epSEE*ak=L_8f~`@uXby"
        "X^XBGx(hc54o>XS;eo%stg27uGS^`wF-Dv;Y<ItcM)Y2afM;xyV~Wo$Ci8QvM6EKq<BB7-GiJ>BF+U_D!-ZwL<MyB*Yj*loV;?Vs8P&SUYv~fbaYiqw=TC-pyqZ&*S;q`cbUlf&?@Vy3"
        "*mrhF3}5pHMot1)&|?>1gy704fb=$^IsTspVOn?xCkAu+7E-u*8?8v%D^+5XYqt_nOLcjn)&XU2kH8<mtXp*pWvPvPM5)sQXQyfxx9kmk6RtJG9T9;tlFS&@Kp`cJJJA81r7sBLp3J$v"
        "bRCLY1PKbw&7Jdcoj*Ch{=n00^<Kh?1#$0_EqjwKyY1@~_cIawvs7?@TN@DL_c&+Cq}?Sa!QwpvmGnOa@CCa~?|`yAVx8B`kHJE>(zn-Ybx60;^>DOH^W;);A&Bh)%I9vb8C67oty>9("
        "mbxBrK~3k>G2#8QXUz3!ndw=&?4+1k@Nvme2c|gDw(Z*7PNW;>oS1|alfK929fFgab9bl?D^@~Dh35P*eL+CC`^#z)(U(8s_K-Na&-%%a)kiZ9y@tu0nWTihNdet1=DJ>!18AzEP$sCf"
        "g_|Ue+IO>6SbgdKrl8e}?f9XWFP{C)J1Fj<K)S6zuaG}z5W8*uzM@KA8@JDYHQ<&`;xxDzRFG!>2W}<?Cm2!96jn9r{10%9d%y"
    ),
    "grade": (
        "c-rkfZByGw(%<tdhN|3JT5Mz4kZb_6MM$`#E}Pr~Nv@vbSdis0D9DnLWP-!_zdzkQGt%hQGMjAOhi9ucSkiP)cTZ2h&1mFKXF(V<JBm2`nS{ZVwftbrcg3BpC=OjGZtXpDMZ=jL-{{To"
        "I(_;`&p!souE#%}zGF+h={)qH<+FG(<LtL!%!Ukq1`{TLjaGMSKJnbpz6|-K8%Hg3Pc%NYV`%)yLT--(-&-($KHX&__uBR2z4Y#w`|2)RO3*W;YRFn}uf_huTF@AYpl2U>IE81Gy?3#J"
        "Y<nDp)46BYHkWPo5)Qdn+n!p;)<-woxjp64+>2{rw00m$C-9?~#ddhj<HPV8AZKCV@F?oSt^4!-1^W;1oX4`4f%_C9m6>5P@Twc~DDdvNk)Sut?hT-Tez&&Ri9hBu4*!6#-#*w*jHBcR"
        "zU{HY(2Z}VJa!%SlM>t(F}rnahqrdbKJ(C>xIB!WP3FFXV9XvxuZ?8<%w!;O)Z=;RGoS6Vp3i<|9iQzoe~&Fw;A?06+OQQ&n~h5FJY&q`F?#@JsW01XvxT}CfvPd~^#=H7#)54OhtQV^"
        "ol8kUy9f3cw%8+h_=Au!(!dmb@PMFzLJKK;*n6f?IProYeB<6XAyf2uhqSRRHrh*Wg>>sL;+E_-RARYf9ntY!rsKQ!FaW7w+iaZlHH7xiGtMsTR!sP=AH;9(=C)^y+km*uTL0o<fO9LD"
        "y1pF;VT)wtPMG0KmQ6*>qnMcpMw1cfS*pfkA{1o`U@(Y#3@t!sEQBZ+L=C2~L<FYBr9|w5Jgz0~G5$vM8nc20<k<GyZ+vWoyUg|%ZRW%ey9`a4e_iC56T8wDg}`wz`oh8Hwb|A4M}S;H"
        "#{rl~pNR)oM41E*ZjF%i#h-hg4gr^$hS^@azz_5!Mk3SGd`i8ECv_M=3Z)p}eia5J7U9?djZp?<I)?!marx*P5IldR#>)~SXpkfm)CeY%rDF_1#7IQQ$8(2|2^X|pZe@|8V$g#`lQP{%"
        "CNr47p*kvJd;XT?U+J0>qC&_SbT~#8!x;x7PSXwknrwI=XN65Y|I9`tlTG+5u5HmR{ZWriWi{{4=A$*Rb{b;+ZSFP1N<y!|@}6I(STyL4t%0S@kEXMVPL<_DqB0D%$qHq7+EcRkV2X!m"
        "p)D{&9%vF?;P2iZPE^_H-#HpjoSLdLsg$S!7Mijvr7c$gdsV7B>6{-0^O%EW1qV}V=3u@*vO6tYNMnRrvo}tZ%n$qyYMn5Af(!5(Z<O;8mI|E<ipB>6jZYKxmUb^>o5SQmYT^x4k<bKV"
        "HZIJvF-Z6h^b%|mQuKE2c<z{k9dgm_y77YDyMbrNeB3ISqyzFrKm9}w0=vy12>H}@!Fh)aq{q;l*#0$dWlioKjx`zBRND9Gxff@4O#a-M2=5;4g3}M}#r`An>=E~rt=(g?!EO>jEf3mk"
        "im<yPLW1GB58San6hJ?<K<cHn6W6F9sc~+Jn^QN6psTzD=wWvh1YU%A#3iVab~W*%1WUw;zla$GvV|?Tpn;ji59}~Q4Bq)|o84ca>^=}hT^N$k<&lwgWtv5gbPuL1ZP9)Hcq>g|bJR#y"
        "EoNwNj)*U4rYLQTIQI`{IN^Q%mHlSV_QfEzaULERnsW1d+xv*R8She%EL|p=1!%)q^wo`>8+hEk1tl`&U4XVD&RT?{wX5`~K&P-saThw7b77X$g>WPi0}+&>y|+U^s=CsLS_%n5-#9>h"
        ">E77Uhp+xW!e9n17G1~oJZ)64JKvsi=;`V=F}Ub;L9rbMov_yPN6}!}Vy>@g&Q(H@5)@F4Mj+2&3UV$mT|ifeI>D@?LL(7(BT7_;GF8d>LFh;GgeQJnAQYOr*FHE}G**CtUvumZjV(f("
        "nI7fHz<qUZnGv-;9;f3MV=fVOg(Ei%+i}2+2-gDsRa}$8Ktv596{8CVFE@PAe3aruA8H7oxa;vrY$_aaH*~LW;ykp^uQh1!atXAJc}cD-7;vsN2iKY?-K|o%Td8a{c*gGi<!wgir0u_l"
        "LD%8-@=7U2&A!(LjgT>DO^|am+AI#rhReP$9WB9u?(G1-WM*u3@67VC1YP`oOc1gk$V6DdL>ye=tXPYSOpjXnCHoV6nH3${vsqbh;q_-5{K-&Fim5#lide7=w-n@D;S8PlOXK;Yge4G^"
        "klFnbxW3V9x6Gw^wfD!&8hJA4Qa5Q6pP}1WpqYS2x-o<1YuYmOD1hW5?_vP&Mc$T4KZE2NNRz3_QFS&8IgXradd*{My0NFVOeKM>lOzFcA^rw8PWM&hnApgxqrkro=iGOA5+5-LT?Dzi"
        "N<$IYT(bM9(o8NH_dppGk&z&>jXkYlOx;+sMW`&tpsFAR@SDFTsvF;cE<&)YuCZg;2Vz@hee*H;=1CG$Vf6rl7L4l(E_zbxqOo~O)I@mStnnL>zx`usNug95@aNqvK2R=fQt-6|c2#AN"
        "^oUS2J)bBi+mdo<700Kfea^)MTF|l~25OSADbh6fV_kG)2RMYq3$g^qxz<5gXdDGoUfR~3&OC_nN~j<giM2d+LpaGC_+*k-GzE$CqZTxh_Em%aD7n{Cvz&%pmZ<h5quO|_t2SP1s+~lP"
        "(=u!8fR<y1YA9+lfx;voC<x;-=>{_qMh#m@S;`UBg{qbtnWh_cP51Sd`!(${DEDhH9_S4Z^mgf84ScEFglyIzbFa3_xxjwGJW&~%G69*nB*#RW5pcp_HgTF#N_2d9^6pHw$J7tzDs`}I"
        "ZHURaEXfQ-f%gbNj3gbyylSlkk&;jV(Td&AO7cWmBjPZnVmqE=GB@`ln{vaq4>Pb*VEDzIe0mHp6H$uB3^}>#0tK;)voJ(#i7ORN9pq)=I^a;ypUmbV@4P!bWS`!j9e&h{1Ea+|WHQaP"
        "j8qU502m^GKDWDa$n36^!-c8gae|Pa@mS)4Uqm?G)$_U-GPHNDpUu~>e#0jd5Mn;j+hdMM=ax@Q=u*^*JJ1}!xgxI<PHbg9CyhMiLv6WU1ApH`h>5?+YXGxyA;CcnDY5oN8qZ}arZN=E"
        "H!m)9!h1T2W%*FvK257LX(|Sh{Zgn?3bh$);{+9<WLc2JG0+r)3ksu$My0g^-W5EXY${@vw#d+?BD?~d{A)@N0GSz-L@hSQbgt{@VNkVjVThe7p^1bqFEmf%DM|gp%+0KWs$e!unDykZ"
        "glEhxlbfqqFEFKGg>Fb}Smt&r6-1<`d0u&jt!#F(QiYzaJ=T~N*K;<N>W=Ai4L2%(UZ0;RQTalq{X<#D3_n^mu9AD%wp;*XKC!_C?6UYK489V9Z^JMM4KhGz>`?$!1}JsQQXKQ?5p`b6"
        "E7}Tbi6A+XLC<If{vSc)#_m1;6meYCm_RPc^AW(gHv(T0+FyakxU7Cy?&-{2Yyb{YdN9i204c`qlHrg~c!;@G1g`bg55D@sqf>Y=g5W>}?t-L6SxzY_1f+tPa{-!Uk{BT^GOI#>EOvdB"
        "qoj0752@4nURLYX2xX~L<y^5Z0l{UBR1rME)eXr#8V|&}u~!V8L}Jwz!E1(P-Na4GOk6ew7eMc-R76=L*?NUBe3!9;?^c*UNiUiHjGdDbA?<UoeU=9Qg)kShl5BjOgP<Hb7xU)94pOjA"
        "4cxE-yBwH_?Rv)5C!ed>58yDr3}#E5u_|6m20TH&p^&GFCDe}=QBbG&wT+Wc=~Oy-RPkV8E-@x_ebNqGn#s=x>@AZ?6h#2BsO*=NzI5Vah@Mec7<e2%G;0eL+@O%mI*oZ}rp74~ETnf!"
        "RfoEP$D~BE1KoBdDBxOe?K!4Q8LCz~l8#Fg6<M^S!H{DBfuL)TJWlm3nAl@?Oe@Zg4aUh!$~;LOa+%2hGL$DW$00E?cjcZA7@6W|m~FzM2%3cf@G%a+G9n!ul9G|<MmJ=<LVN5|p0q25"
        "Z79i8otewF>;W;u(_(kaE9lOo<v1a{BU(PJ+1VjBI2|zKk)g5LRiQkUu;yGvzO>nbEt6&8&!>bKf@N*bL=hJT@NFhyYK+!*WwfqiI(aH4+OL%&k}LV$E(Oa1$N5DmG7Q$+SgMUQc)4be"
        "##q3BokJU(<V!_77{7wz0)%X<p;OE3;dKoH3<`-5oes3M#;sg$uZI_5SexDEk-Ty5|DNeSyV_mEBo;CV4K&p-L88ANCb61Og6U&$LVCACCbE#9=jbFVfljvE=?G+{Dvv;{YZ?<@=~<gK"
        "(v{f^P)+=TzMRAu?4pqxCxk#OdxIN~gq*<f)bNRwu{O^1v4EoXFbUvat(VuIOQuID+oN=f=xP|GLQ8AGr3kRPnHSoJFf*ql9EqwFM-Ub#)`{3bA|_TMC^@%Q(4^{}RkQ4M-6$lNG!QF#"
        "5~a%310wgs1hZX?2XMdWhWN8D{uLJo;@_bpyxgFa(t)vJ8^V$z$7vlcocmPwGN!acqRoKx>00$OGgCR!wiK#7WZL~i8$!=;e`jdqw;#B)BZRtzFrh1)rs2k_SOvdS$xz!b5_KsTGR*9T"
        "5dnP!f%a#Ji^iX@9QSnA+7z;@Cg&F*LI@DtkRJupneD{C*$=<c9=Z_^O^tJSgyCCSkfWYOE$%_o;vN)x53&ZA%`za6_pjp{3=^=tIGsU=hxak+!}U)f=-#!xl6s?vU{nQ<s(0N8@*u&B"
        "#0xmz%walEaghj#FlNOTg`Fo5R^k8=CXGtLqn-+VDoxN7UTp_nUWODA&wa>-A)p->(?eY#`@`ZG&>|ejCJq8N@&a0cGoC+cU`r6>^Tz_<(!{`x+NH~*Y5XQvDyh=kOqVmV5`apfDOr|6"
        "OESHTW@kfC0W6igSaQBPrFj6Hl3KVCd;j61PzN`fP^enL8%!5mJr5_ggPYQ$_z24|j|_F;ItUl(jL==h9-9G{I8y2k^99VJoLZ#PSTD!jwaP`mJ^OgJn{;q~0TMh1F1NOr)y?hU2FA`P"
        "0A-Lcwb^Tk>o_}FI3A|XKdCeb%lr{DtZg=nBNI>wJxS?qS(k+O60lqfpq2=l1t+a!&$tg_XPYtvW<9pg9^ikg_j_l%m)@8C8u+|tN>oY=JK|DE!Ay(W$vBQVpNTzw({2b>=mmIz&MQo7"
        "<o4oDUu|3-_+*u9!7&->>}cSbZO?gVDkw#UL4*kexTPYqQAU*WU4N03fv|}M`Nz*cvu&-4EX_H+7IB_byb=T2@-TEw%qOm)fzxV3U~jY@T0rm-ZO~!Mb_wjf2)nPtR^<{z_fkW8k)<|7"
        "?~^*WHj<wgl3dZz7IYG0ivQ&{A4V8MLt|RnRY|?-jwW7(c<g!(@yDW7C7){XEEMp!N?@l5JZvRE2@Ms{e&9yDII;@ES247&UcJf;Zhjo*xp5##<z%ca<I!V~^E^LT;0HFsIW0$ZUElHM"
        "V;&ijMw6Co;1>is_AS^%n4(EVE_G^5P)Yx+Z9613x$iBhyZpo^q3uYs@|9zR73D0&cBQ3I0T2WS6}rRktilN30AS_g%#r)d`o1=nU`o~ffv>3-4c1QOJiO*s^-#-M+^>d?tx6NH5Wr|#"
        "2IZPkPy&)jJEJxtKK$duD13|cYG;Qz(!sp@2h~dPbrTNO{_OB0gSou3wcS=KL`$v^LcqP|Za@rfF!};Rn;EVFNMbt~GAlb~oqjKQ)XzRb38q6m$iclxo@}?wyp<oJi!awO$0|1x8IrA9"
        "l7Fe9xMNk3`zlLqy^nDE4N2@*l4$j7Xsi+IU@bZa)%F$<i)m14ZtEtXwaSnB{Tk^0O6Wli^k60Qb`A7)8T3UVv^Y^lu-omTwzf6=Fo()JfCs{=k#++9yz@CDr<@A|sH=)t000_C11Hi-"
        "Axw2pur_10e3kpllcK#$@8^xCh{5|^b|UxCewgtP-?Rg3_8Pa!GO>Ahi&6Ql%|sOqOfVJ0;QogEWmvydhT{E8K!2H_&KY6qCVfAII@}W5eKDJ|J&$dRwHGItj?gmG+Y+1DvNKwU6*r1;"
        "bLRNvs;E2@80!K%Plx4OsmsMWsPXwkdPB0(O06%<+W32|Zm>wYx*NG;2lOc^Xq+eSd6xdYILJ7F^Oxk0(e&YN>x*<=pLf)wj(Dy=d#P@BD&Xj04ldDNeJKXBmo~&v@P9~4GQ^Bo*anb~"
        "t98TkP%6Phct=LgWa+SX4F-8kNcdefmaxGXN-SX(%SC>RLT$#fB4=r{t7HorhAJrN=a2ppChPOZ@e-?y&mZ~SvJIC!T$=iJ*Jf!>8cB@*q~X|TIvy8QLegXjWS13D5}}C*FA*D<86mih"
        "AtS+E6?g87*xkRch^w0DS7#umcc(hCZlYicja8e7xjFR$(kq;x+sp+50<0+~no?1|P%Xq8Xb)=9_@&<<ny>XD!Y_$;-C4w^wja9=1n?betIs+ItYftyVyB;duu1rLU_!zMbn_76Vet~;"
        "df`0P<5rp6ys4ETW*c`K=mv8~-p-oXfqeaCkTtIAc4x54u;S7+y_%qQCJ6INl&@!B?eYnoW`wG*>UljXMM3L#Mw+t1q?WY)KqL8Nn^!FE{BR*{JW)!O22hk;@+Ppts)4mU#mUjQpjA$7"
        "jaeJ5EH-p1tXZ9jC!(vEe5#p|!LIF(nU5QDz*{5%uqYIJ3pV2MSI&KsA9v=o{3G8{i}EFd7pr2_B5x~4;e8Mrw5**BKx4rV>q@m3Wzx*%ZdMa5`2+MF44c-HYs#Gutp*;FSjiX{tEyyd"
        "HOvw%v@2HLut5H0w@2+;TpRmWo7s4519aVoWJ{`+VT0q^WTUOViGGX1lWcBjRaOj3M;JHUVZdNh-4}k0vV{&&0fGCs)nntk<wIIghY`J%SFj`j=6X|nZq=ycT9e1kup-#VkU3Cf*66Ai"
        "R4D67g~I8;H*STto>bIZ8%)K1g-(=lTVMMxW3A~ltmLfmJnZM^VZUk~_8ZQ_KF-7b%1~7`$;GOcUtUBRblE3=6yVbJ7y`?8cyv{V_7%F0i$_(xaf8_n#-%=I$J~zGkxQ!vM!#2CIT>7P"
        "P?zsc4zunk?GQH>dmQ?8g89sY8-G1|)3KD>QA-pq*0lfj{#Y%Wk2muE=$G%~k9eisDH@rF3geS3R9KBwe?1zjS5uOCr|2l7?_0Go;Qd;=n?qf)ese-gY6<s$GW)rT_lhw}rBQDRDunWs"
        "4z(4M%xJ8qEvuHY|7#SaTsbOG&sO@OLA}BK(QD-^;_nqE?{9N3tMtwRZqcy%Y-WdI?Nyq>&b2*b0LBbI03Zy$Ii0aWb>ofZ0l3-;_*dN1EH*+|eShysbM0=m>O)86x{nlWvZ7hU`*`kN"
        "l_ESe2uZ4E>qCQ>1WB#{U(|KJSk?KWuJc7{=ikpR{#j#n@r2}b#pF2cVC8a){i`Etn2?d$6c=o=srvv?0R($nr}!=_O%^*`{FrpK(K>Q207%VU-R6Qu%fFo()N8HS<~8<5MIv|g#q#=H"
        "K{es|;wj;IeyhfM?zCq2%8zAI=95ombWniLd&X(rHCC=1PaC>MTBw~yD^n5Gq%sv*4YXL5zifAzc6!Z`7ew=rGvn>2W0M)xYrET*Db%He${MA~?|s8Ihc<4H`h6gNf?=76Uz_5Mwhq1@"
        "u*G`vZ>TnBlIX$Q(Jsx#xr%(B(pfka$~dWrMQ8A1qW?ezv4s^^Kg$(tGH8ggh<YV%pO@E!3#iHv<+V6p*Fq^(sIgU9A}-%rFOY#sTeLN=%?3|2h$a3b%kWWli;v)4d)n9cD2=LvWv5?R"
        "0<~Kj`1eUDBCA?QuFJN8=AI?{G;6~Ds9!F+4DRY(qEU?+J3V13UsmtllRDOKoI~{2$szisIfO7@J6(paUxP8a=MN057TfO}Kpt><2xcwWHd0$`*|`J^0>R~{V+73_GQ{r){MP>PVSm_1"
        "lV(`vutz`o>c@k*F~qIo{SF=(g4df9V*xj}*R){1Q&rjhbIXkxLub_+I?-``*s;p|ivCw@G+SvDPtw(=-kR%2Ao!K@+;^%<tUo^Usve#npLkXG9nGifR7`5MthY)-dcL_r&6{g#|2t^v"
        "V0}#mv6N_Q=2ntHZm+Gu{U_v?t4!da^VMFkXy&<iMAUTV@tFHOifE&eL8n&FT<4ZOfc=XCGJV5|(F4*qp}p%nbbK_#bvC{sgs;o5S&pe(Vf^uP&iW3@ntMOud)w8j+C`a3T=A+#<K@qF"
        "RzIzknT}PO=!jR9nyqiy4Pxc|L{qOt{29y83G7N^JZ`|rqR2^I*|{>>{nlV-cG!3+Zk?65e$&G6D%-T(39+cf-g7U4NbSRH#(l6x{&i;t8LHSXtacV}$^BxkAAv<;5G~@%<!jm^dhx$Z"
        "1!q>xqNkMv_*P{UKI>N_SR@D@Y7nf*Mz!}MlJ_7gFm12Kv`8^6YB258NTt6zHJQC=@&;Q?|1WEV+SgO73iw~D;lH*T@c*i2K5HpnKI_XRd#hdlZ1%khljA3?QoU%hePmVip54_t@H1vE"
        "dALvye?(c<uGjqR9ybvp^!z99wd&LtFrAeZk&cQFtloO-3?hMk(Pbwe-?De^B&I`5UdwZxk8neQc=!6mcS1fD0o<1OzS-Xv*DgeW3_7jMt6y9K;!6$q5(`JUoptYdguCh7m~YXM8Dy`c"
        "FLai}J!f<P=ght4fqw&ZvB<gM<2ll`=BC|dThx*PI*GYad`(vcba<R$8c*ok9e4coU*cUan0TF#mRF=5qV4r(qZQm{UYn+~x0AP~=^VezYtxle{{*^8@g>!FQofs3mUGg+b=H@yKe)VX"
        "6;_u^ck`46mL#iuWQnS^&dDICP}$wrczPXfvA6c%&;F1N;P2+9zTcWU>CWcSjgfS5<ps|l-Q`tP#CR3aV@*l4UCgBjZ`@LZ$%<JHX*L}$><4bhTG9+(c6DJML(?y^>6dKNEZN#^mayQD"
        "k-q1TUx1BFgM_6Ip^<sOnlLGE0#?&(Hv#`r297w*40HzBvg9b+<tk4^5_v-E-pI<LptokhjLtg4)2HJ=EVa-9MH3GXiUU(mPdT1G+NKj`rgNYM9{|<!=}f$U_Y+kB@aPVDtA0&0TyusB"
        ">4ne<?OGn4(sJ?5qOuo?P-|;ny-RU~SsdB7+VKE^->{Mqay-GbAefd;WH2kEu@b-X@#Q8jDjxAtR(K2#@%t5`?LXc4<}e);LwlvrwpMN1wB(zF<@Wb*#p(~8W`3AIgaKHm(<F;eY|Iks"
        "$7dBw;X|{Xs26JsxQ;3s<U;i~aHGZd@e(~UrOeuqrj$_UO}T$r?;HHo!o7B{F*0?{j1@1#+PbaDRC5bpD-hLWtfN+DVR8kcLF2W~%q_XdmwPET^mEY$^;x0t{@Tl(gbl(EUt8}iM%FL8"
        "?9}$h!4yv*hOl|=kEv#QJpcBsHgJA<iA^pOh+HkUhi|PZw8<v{<Ol3F)p-^7;)A#2=7&|#*}I&MeC<8-d;J%VJ>faI;u|nSW@O-)f->muCP2R!_eU>ZO?FK7AN~6h*aI$-{)Qj>b*FeN"
        "HbVR^ArB4?U^d`)Jpl~wXnvHA9gG2a3L7I}Oi(WY=mkQ>pbWpWxNs)7p|`fSp%wn<;YSd+`>(cNy?EJw^&$y;vP|FG6uh3(yRDFVw#94Pkf7&c++dcx6{rsG+gAtorKk7}TVxZ&JfS2&"
        "%w{ra@U&<wa66YL42Jl*&j#vuHn373ahTKDmfK2P^m?R$g9jt`GutT~jlTA&cp0l!Zr6y4LX?<%tqKn<M6p^GL=Ljw3P`>?ksPm?BOw=n_9*z2-IN5N$>6df4e)sx4fsHw9%p8{N+r!F"
        "$;nyL{+1znX|fJ*1lgHrQ_Xbt6A9w5JnV&z238-5COHTTdgjn$GKTj#=;gC49swo~(W7IAGpJNHSCo5r6E)$|vXIT4)ok|7vR?39YMeu*Ljm_oM?##cm~)y=na{*CFfp+2cDuxM&B0>G"
        "@6s%d;}enad_wDHjucVH9I9+q9Jx*2rSJ~5Jh_ACvsro8c;(SZJj&&2HEBY<Pw8iT%Kse8LOXbf?DkPArei5x7Sgvq9Y4{(OyCEeKKTFsg}I-VgTckf)|b3n36tkx;gL887zCCc37q!^"
        "v@knlVkTwPlOFA}UU$$-J_!Yx6%kZA3+YKR538_k|B_-mHHiH4US;bSJ4tJO!Ll(CRd`>fRH(XfW1MX%E<&`!eud<X?a~<w6`lQ(c9ztK6UK|52sx@VqdRCt`}BEpvqEL`NTb22!6M+G"
        "AY&tqI`-43<Dg;K(XR_Tenb$lQyD-!$y>;ydE)>ljdBV!iSUb3@<)klnj{m5M!OFh@gbzr=nRt_M2H`p!@nz?(>(8-CjTvtrYhah;N+LU%A5`e`k5Uqe1|0`G2<7%4Ka8$Tf)Er*Mo<D"
        "-=7aI1f`u01&S>-#>jQx@vawK8+3lG8c5Nrm_XUnc>~{D9ENy4zTQK30=`{+_smA=gmHvL1_Sy;kYP*z@)_Pa89$&>Np!!m_jJsyA#Zde&vkeTtq8-B_vfCceTGLIiHjei`D(kM(9>A}"
        "emll@L*q}Omwaf4+jM;I5KnlHgIG?t^lNN(T=J2YN5<0=cw_Yw=96KjpXbTVBVCf2DTU*rSjX@Z8NoV^OIPwq{%bfg8pmDMg!tT*vrO=?IfQ3j5fJDA4r(&+L}wpE3l*NwCqIZQ6a)OL"
        "%$*Z;;}UH6iCJY3;L*f~Ktt)IlxPu%u<`N-n#x_B|KsrNjBP%DOqwk(7+ooHmuz=e+{t`cdx@;!C+&C`f+_G9W~TO;c7R_wWURNfeiu1RaNWT(t<Oj?u-{+1Q&4~VnxjPF+LSsAa_w*T"
        "(r?W!Rd`5WV$nKogOrl9uXWuRO5G@%rmcVb`1t7X<J-S}IQ?Jt`t<GL-`{-r=X-=|)qNBOx;67WJ%7CI&g}79n7sX8%q3jkclmM)|HMoEQ%?!Zzx|INJ|4bfXGb4S-=f@v5+DpI<PuN5"
        "G7PC2TS7}IVd?eEZX6tAkZV}x@-Jq3@V7E0{J{m2IL32O)NBP_g`)oos=CW8I!{~Jx-RJe^p!-gic&5<>UDgGl)n3L_~z{?dwY8N;dB=qu&}9mmj>>!LBH^Sraz*O"
    ),
    "stress": (
        "c-rNc-EZ4A5WwH_S8za4Qh=k`a$5vWogqkFG~1dDahjJPP-ux#gvg{y(vH2<|9g-6a41<y()D2vdr4^O?#KJm@s!LnAvJnHDx>#&y5<4eph${2!d!%G6x=3h=x0&{OeuW0w-*SmG>Vdx"
        "p)o4=T`J?{m3NK4eM8v&brGeBq`qX4tBp>f5>Uky=v?g~IF8df8zG#`v&mQg)7eMdLu{47&Vnnd;g^!Z2;G1zLcmvwNlh>tz>|}CM(`LG$6-h=PYGUOr-#g9jU8A`10ty=9xr$QfnCQr"
        "Y@)mh_1>_ii&-1X9MR<6=TA<^fVXmo75C_;xi@Ijv!fLUp&!%CAFkf5e>7n4tB94y4y$8VcF^8&%go#wk3Si_qkoAV@D3lj;7~71w(_I+Wj?M_QL|<n?i13_PqAfhlUhJ5*;Yr_E$np%"
        "d)>lbKfz{SYsH+wBEoj?@~s$Kk=tR!{T+r;D6D&ov#l}c&=_z#;kJg?q2ZMp!#3}teyewuWjg_k1|2GuX@ebaBCkWGvTfjX6`B?a*S@4YX8t02S*g+1(=Nm**W~iN$XmU<ZS7gTl+L@$"
        "G}snWU9c4!R>Hq@MY<~lVX~Zy(B~|Ev-SU_-hW7ze>`@!{WrBYywh`|`B{WJnjJ+H*m~CcwBMQ4TOL7s9Qsune>kb-okFXAJ*yT$*`E9SIR|TuGZvGQ(*SwTdfawP&@E?X<AbX5`p-qi"
        "j?4chDxI%DqD&Wn7s2y0Digi_Zw8SEbeHfjzy8dbFi(vh_Y&oUk=1rd9q=B?$+g2P$BWwnM!C(S*Viz;MM5G{%wsx0A}Xdb2R(pLIi|tX2UA+%a8gZ&U-FS|D$*sBJp|`(r^HteW)|Gw"
        "!mWaF0sz8CXqLoacn^iu680ezXncgo*1KE<BdQAJ9$M0L0jV)gf{&q7`cT0y&vSa7KBZ;C;|6d^rHwO^kVWtVo=Ha2$A?Yw=}(YNhPuFzB13jvGbpPOqI`XI-C)x&wAn_mL4i@yP*N7@"
        "907Sq;@e`~fT_jIh8dMoy1|5cG0eQMb}?`<G;C^`6d3Kh(wq*83TVn~&RrYI+$XjvR@F3k@Ur@M4ZA?P!85na%XsDre4dwI@=wG{3%^zZZ9c-?YzPsr>Z^yIu8AzOfe~-53ur@zDzehg"
        "mlQ}auaQOeRFRmkHqP#AO@NdVuO4*ZLW|sN<weTeRK!HN!7U5!h~p|v^+FYm=y2O;Bv7{>odol21s(1RYi0i9eFlF`FS<6(Q73aI7U0Q2zu$)j4W9@hgwJ$o9Ub7(-hvwolP2jhDWTcD"
        "evL@A27k|h`1{nINXf-y6|hVvf;(=}^u}X^Cl{xmCm;U$a)Hrr2%8`IdSoa{hhT*H$j#RPbzDf}oNQ08e9vtF9K;4L6GQs@csey0{PFnoPjC&MnD*gjG@S5|cztNzHy}IC0}6}k$y;Y*"
        "T!MZ0>#8&f7=aKR^qtKOoV(fk4*LyPo&"
    ),
    "reference": (
        "c-rlK+j84Tvf#VF0*dgAi7~~t9Q$xWl;p78@;Q#9cK6!t-iV`Mv_TS-U_l@Sg0wU;BlaWq3-?PlFLlYf03z+~nc3L&gGB&USy@?GS(#Z`SwH-c{Fc|ntjMRye}D7)$2Vth-@i;g{Pb(`"
        "VP3BDI{DxK^M57p^I2Z!)g({eUN6f0I<K0nDdyFqAAU$qZ?j30yecl<R!#D@niW;i<jdkZE0YfemcC7Tuga{NK3OL9s?3w8$(yXc%9hC_ubX9xFrFqKtKxb-U6om#yq=e<>uUdfK3z?)"
        "k)-z@@7|=zkHvg(nN>|u<;m&IDl3cTPT|NP{{8ij(0;Bz{aRdHHhEQ47s+1<?P5|i`=;jUZBu6x-3h>n@ZSG%ew`K7{x5YguZyPmJ5c3SomG>|edxjdtNE&$a(VdK03xeNSxob+N~Xp7"
        "_p2YE55HgalV<*VQ8oRfSmNL0hh&d`an)by`FsXVKz}EQ-s^dFQLl)+ugm#zRU?hw&8vO*um<v-eteT0?VltxGVk(o37>vmEOLeU+h0$UvtrgDD0r$SH4jjkELO|Q9~Sckyna2uUf?)="
        "td>~=Pj$Y0^eDew%<Cor#PWKULG$n7+kH~!*>ql&cS*InK1{~N1r!+Cx6{0`Z#No9bGOK0IN;ZD@&rCTNxmjepicQ@_~_AWRq;?}<0WuP&j3jE4{Ekq)m2g@N6E7)d6Dc_$zf7q6Q=sb"
        "WQx@@U8|prBaj{?NtrjvEnuSB%hG;wXCKGu5XyYHEPxw(cgf!IF|?Qh3X^%Ygswoz+vG3F-H>3wAFNBAO*EG9focJs2Z-nG@R7i?oLp~*XE959nFjUsYcf{9Q{B!%HMEWPOm~2#G%Wyj"
        "nkIjfeG{0>%K5zhu~=_`3wQno$pqlXL-VSpSAXGG3YA)q(oM3@6u5EPo#aKiU9$?{zQJ^#x`fakar^&u`u^ub;>}|iBVx*DRiF6~n%)dmxu4&idc_W6#onF%`|n}VeXp$MYty4TYkFcr"
        "^yNGNFb7r25cROaXET`1Wj+6rRQZ?Ww65oM?+Ns?SR&N%UGn$5o<AXu#A?ul&jZ;1p<-%)iTFb6@B^CA)uuEa$irA-AEpf!*q<`fa>p;=jp7>YYbu6Q5url9QazjEZ={47hx+aEzW`T&"
        "g2M`Z#etm9OB8>{CrLK2xDRcWw?v+n8k$H4w#Mm=Ely0+(a@NF{q?T`(s)2rQNUhbFQU+(+8EY00A@MAL^daYe`6?p;{36Cl?@cR70F7Vc#UG}0GPi_PUr!DKLe5(1m5KrPVb55PT++g"
        "7SzKbhN_wu>8lzC?%F0bAYV?W(LO2AMyw1XtTfjAGLC)CME5+30**KV80b?bN}mg*fVlmpXs63)!l|<Qb1G@{VKwgR5Ox^F9MTfRn<d0gtFo(}OJfwSQJTA`+in?DZG$jtx1qdC+b!q5"
        "A^XEPdgO%H4msbTAa$pl5>h8(IgkTrtAa`tV^<s^8UnzB;nR|OAc^y#p+;+6b=lOYk>EhoVxB{%K0Us#vH8s>=$d)>0e?Wb%_o5Q$m%4ZQhI914K*P&l3cymC|usYd-FRl8mcl%d8mc&"
        "`dFICYA9Azvp4npnhW-BbO&@@=m69f^-@vMPDU<HT){sB5QmDD2LNn5xJe15dX?j=JavKFiLn)M8YCAuzlsB&WT5^4_$$TESr=@WYrQMv7Y*6G@ZnmK8$&uKcqb_FQB+&(#f*Tjq@V%g"
        "z|TWnQ1yuz-_b#T&1;xIQ2#3o`c+X)50fX<&XZxX&dL=t3oVPH#5$|tdzD@1nsbNA5?~&(PV1G<rc)@L)fdY{YVUmHmsqaGP@>Fd4VM6JMSFxF{K8d!!QkSbmpD>T;7YN1YeBL>BqY!R"
        "%<T8dlBKd`SvF_7P|Ow!_&lpD@w$iuh8C2DL4k)i^ZFXhz9Gm-T<sVWuyJzTkT<-lyg$OI9@qia%7WMKI2`3*DCVZ0x+TA>l^uIkB<$h5ez*)8$3?z0Y+@*(IHjfiVm8~k%JQM{n_T1g"
        "%@^?Vm@KzF{&U3t^TP@Mf4n_okALqNYV*jWZEzn(4AY<H)4U{+fkO*aeV<R}_4J4bv9AaG1my;Zn6Lm$9Qrt`+P-bVR@qPSI<Im00pywjN33pv;Mu~jFZ0RO`+N!246`nqtXVB_N@qA6"
        "*VwB=)wzvdW>s-1Xvwha`3PniVfErrqPKCD%(J38y<OB~(B`ul0Q)Ih9I@!t$dX9Rs>WM7%c6QsKR|>}^h&7V@p7PHqDljBd$1r_U=y(z0Ic6KQVP~u@IMIb{CwR<LvA#3z<LWWK(-67"
        "0!ZtO`AstOmA3H!pxd%teC8`Gpqh7R1d9w~N2}2cbgCX#K@=yWWIlrxNR=Rf8f1l9BCYEHd~lIBy>*(rc%jq}S~({g!<2xt-l*)WUbO~;9;*Ud<V_B>d5+M#C4%ci8&q*4O*l<UC?;vA"
        "Gz|ShVK5diG%9562^z;#1VzM<oU#X3sj(?EL-nxt>2Mpmx6|8<h$MwpMJB0h(YBGpXfFDl?zi=3g3X#=fSLkb%z=ZA)9_86EsJqMzkAA0`Ey<5P<)!8mr^)DaQXurRTl(3S1$7&AerAF"
        "=>WNxb)DTE-6tS9YC}>|ZI|;(&l+4iPWnjWs(~5xAxE_&Zxq!|9;IkG&J_5=q^VbVvLRt&U(Pb%APsmaA&bdSAie^tnD}570VGI$xpcgPKEg1(Ag&DTH6gCXTwssG?T&YTgJZ2oq^A}-"
        "KeDo9Zvys^=Z&bg=2`<JrQ(ypRerbZr5Xk^>7JqD;4)kGaI)Q7(27oD=+G5APZIS%)m7!dn)F&)7Jtv#ZcDMlO;I6=2K6%lZEG;!X@`Q-i%Fyxq}5PA5R7szo&i%U>&=QDt`M16YSenF"
        "G@^u#iDw}KcDA`#SRyK3K`A#;MrrRX`N2Vl$pvMMb5*@g5=}6ky~WzpNTi4A!uce}LD`#^*v<WbrUIWBy@j~FFebX>4uresx<!I%)VI?J+Th<PLkxM;=)1h59JJ6tn*0U2`aP}qZ11r<"
        "&$R)VDLqX?p4tQ45-`hdAF0?kb62#Y78fPfRoybLE}F~a2+a5>)+~33=`}Z&I7lQ-1~V|RdyJS^2B65>>1~8zg>*;=&;a^;noTZy#5E}{J6zdtQYzqr379x&+fV2qC4l~ims*^ik3fJq"
        "c;6>n_z(bZ`bqD1je=bF(a*yjVfm@&T$K)HMOpTqY3_^8Hpce67@7G7@Xl2iS&7&~tR@UY`{CzbXsATj$F>`m2-l!n^>RWvA0P|b@*vXQGo!hER&rX8{;bTJpByMuDNR{^qeNL0>-R*1"
        "XG8l2mP!3a?YO97M+v!ZRgt5llA^x)JI?L{K`(s!8D4VvA^bkV-J#D<pSlzH<vGJ2oqryQtsMgRxmB>^=VNRU%QAqcPlt9ctD>q0$mzCK#OxZ?oKoOyUcVeKg`icvn^&kOy`HaV&3UH3"
        "ZQW5bc5Az<B|9!;Dv6$$98MfGpts@+R?=M}vfzpbP>xiOkV>Y@KvmPvY^_OU>1+QIrJcU>g2{vOC}<mzW->^`4V4O_9sB{b;13Z<?BTtH$#l-u!EBOG`Xe`^KdL9Y*Y_am2OjF&_Tsm!"
        "q!#peXdK!{IeD5Kw2gGY)Oy)+7aH6Cjng<(_<>LwZbd+%1k~9-1~`9nX&70IUF0-*j~rHeusJ&_`(b<Bj+v7B2@3Gj#;!MaQSqx7$dSQ_4T#o{%Y3TmUnf@?xwJ&@ysI|pk$lDjsKBaW"
        "#PUy%4ORb^+`%8IvDG;O9K-iyA4^;PMB{g)c?5(d!BHPZ!JKA@(;~aj46cjHxrHtMg-h+Af{0bZXgYTmm1FA24+PfE2KuN6ZNo;aM!`q^n{e3pHgKqoY{;(ran<B?Q|J3rbSACp%vgG{"
        "fR!%==s7xQ<^8J6g>yxfp->QL5Oj0x-qu#o+o`sLP>hf>h)Qc`5Y(DqIc6F@wi#&J;S)M>NY|Q_*>cI9(b$ul49GBv8(Rq~4KW+Rhp$RQ4`Zdd&#Fv0|AJoqppYb%D!N)Mwk^7-i*?rI"
        "Q1rI>P-b9HTgr;h!1lk+>3g>xspUkynl$qociO=WG?dny*jyINfoPF8+_9uL=Y^cm1z1`T1f&{irbXZEM_H{J^f{2oj$cgda}h6FDAt3d0Sy_7CctVjg+K4+)hitJo-xDwNR8htgF-9o"
        "c`<dA)@fcg8R?0*-PGd>eQsT0S;d@GRBv#TqEvF<<;M9lv;;Nes5DX$U3lC_)+BA1Dj}cx(hZp!-V;$=V{_tD9>DPqT~GFAoc7K37y97{=~Q=dqen>77G&=nKnaqHF$<{4CV)YnupFm*"
        "Qs5Wt9>h)9pWmJKMQ8RLQy!@F-WU{tkL>)Mdbb{pB6R$$Z3=*$5^X+{xCLp;P>DRBmFtZ5)h9%iwI+k@f$~9)<p&Zj9beGytO7`O^Z|ni)^q65ykq>aA9D_niYPzA{{b|c$5~{LzK4~m"
        "xayCs5hbZYKhVU5(^t3sIq>>o>&8(jR%FNVD{%R2JioOav?}Hnad<Z8*v8lMYE~8#hkMt>9PGFpH)qN*?dPn<Pso3`)55bW)7Qqpj4nvJ7&qAI7dDp9bovvoroCcn`*+QI7S=R(DSYk8"
        "rbJ^#JX=gtm!0gOGG^2@C}qd>+Tkx}AXODLln9&0QoX0OVJe1GsWhr%y`CN_;&>XZ7ffVYY&DgWLw-ris(zUcv?fBEDUr#B5hPYbNKysO`nCuMqMVTOrjhkf09ht5$OO9+1)N&8H*PHw"
        "OPQT2N`2fCmo})~xU}^kz(rUlM)fokNcd3HI}omlwKqe5vV!^snklJ0Rv&<6si>Vf+E2#7=2A(5Su54bd$UAC)yUu}0lBKr#(K6|BCXw(lnTMZ&fy%r@e~);K3B${DLMh43A@4SvqQhR"
        "kES_G-JrRTEzNyY&7ELtzQ~<jb*zq4cM6Q8OJsIMvyb76QKpH0MHsr@#DvG`BtSV7@a+|W1PzD_6sEI8a|AQlMcXYt>Kl0s9p4N+|AZJ&<qsWC-L+3F(7f*<NG=tmb&7S>FeBa7;5j<x"
        "+LUpOyZb+9^tWcVKZdveBxXD7V79YAgW1k@W45#1n2iVY4`jBJt(omnKn=?eBwRtNpXH8X;B2t=DV$=`m`I^kS=zS6=Xou93=gOr?nY6d{9)_^IY7+lzHqu?ULUrM_jw^l$;M9<h6kmS"
        "M6>Zy&kteYY6p$Ki_xZl#WxFMJB3KWfD-~&u2r!=Ph90+?|ZmzYhO2O*S8U(oInvREv9Y9m2Kh9_EnKKjAY!$q)X`+Sgd_4)-5VOJ0#cSYc`I72W&wut*l~_d(sq^6Z3PL#tpk=)UaEU"
        "A)Cf5e)wdkE`72N8>0m;9p#=kcS-AVrcLVXeGx3FK0!;YDk-;|nUoyEihG^;p+5fsqj)Gne`#N~FFbf)*^6yZ==tdlVEW5^X=O?=1q@q6%r{FEQAWs$W8YKTx(F8Nu?hj4a6mcr06UJT"
        "4<Bu@uAEO=1kI#d($oi9)M#N0Ei;k&+=%ch?bQc^`IYHjeK3s4EWtNyhyg@xXLj*KDR@GTc*tKK2jJ-q!30Y@ZP+7gd6_j#e-(4;S;@*ds@%I&_*?wDiYZ!m9T&yq>J@D|wpjKFTLBS|"
        "#@Gm2n%cgR$B_4U?+=#lF)Cs7vVGrat;flD+WZn_L_HgOa<P=!8OXlU(aKDh$HT;0s@%z7x7Ieiim0J}!z-`hm1BFfHB52dvCTqNUTrFyDP|a_Zx}~UDI+#he^SRhEIb%{LysNaIeX9#"
        "oBS5pcVf6JJ>2iwhr9B}y9&m;iVb*`qE|jLAYuJUR=usz<GY6yzJArCQ>_VvVT?$<A9Jo(2K7oit}X+_94<ZKVnD($Mk&HnUyke-XfwsrP`&VzSLwv7<SICN9IIjHPP!@<<uE112ZI3-"
        "+4l$%^H`Y?FkF+>Jg9)h7Jewji%8edA0<8xy^Tup)vBEb)1<41aBbf&mw$O@^%%eSJL%yM9qn9XFYOZo7Ie(=pt9t%e&?3sZ2?6_hA1}>HsZ`Ppge)Wfu$Z+1&a0Vag@5;ed6fO8FV4O"
        "lJw2yRaR6@Ti~b)6P*^z+=g+UyIWzS2O>$KweyiVM17sz{)ihS97+8ZV3Z~8h?S*{AZqxiJ)NE+1&M-%bNy3zW07sKh%*Ut`NDTtjrC^94XY2h<U5ff3PIi%K<r?a(HWs}-(as+4_lTG"
        "LaNd7!i^^!P-kc@xBqWGP|%~JGyqcgHm-i7eFVB5$=%6=;gpI4Vmp4SFd;xT#?1$@tAN3hgB#1sxha+h#qu=uLlbX4IPxn0AcjK?E^A9SAMp6s2NQcPySf5-Lj7d+b7SI*mDjzM)4l$7"
        "{a12>&WoYUC{}o2jJl2+dE#}hx@uL->5ap5)7*5~_HlZne7#dcBonis>L0oFBQ%;aGKNO(K5NLYFHnibgKfy=`ZJ%kd|v58mLhCkPf;CS{qTmgGY~$ViwK=Dx}G9M-B9U5@Akf}px)Zs"
        "{Uv&%i2)xHb?g9tEB>2ux0nI_!wb-$j?~y9J4WyH<C|23WV~D~e#~d2;ny<w!aI-l8-8^(?~RV1u#M<8?&ThER_Azhz*H39(1eSB$)=wpjub7oo4Lg^5|n@9g+OGB1qyWPC^pj_%h31A"
        "JFyMio3{8?1<8$aEu{6%Myn09(v7PKs{>gU(ZHxc_+zF+Ij_iwiql-~^J5c1sot}`g{{2?wo~U?<>5Cv)=Fb-KI8K!l-E~aa1_hNx}jhcK?TM?<f~BMWjt+<2Qwcub7?k1Lpnxw2?J`}"
        "Df(Ee5upWGskb7iKpm02H)fyh&G{_{ech&%nZ*4vG`UIGAc4iEgaypP?k9IaGis@45y?qS?u;&Z?nJ6Bb6Vp44P0p1@!i~5-DD+Ld>Nb#q3^eS`h+i4W2)CTI^5jZ`Z11v0B|!{UKX>a"
        "XKf&PhC~jacCrt6(XsPEcO1J$5)KD3?J#-jmKbRqZET=klFn@h-rwrS20SWPI<g4=5hmznBTVf38y&g7GMt7K#fjRrE6F2>udZ`YukpB?IT2!i2J$Bs+H%vPPxei%5e@4(rf)GYN869;"
        "Iq<?A_G=U!TwLL5!}UCC&|P!qyt;Gu<C&xDyKqR2YZ?W?d3}pPtK#`?<i--$FsZ2Z`fjM&9J<>fY92yOE-t^BHl7~4jf8t9$gaqVw`pqm7bOo+=X{j5SGe;l+&LATxo`{SnBpfCU3Y>7"
        "9FB4--MN)++bSt(QCz^XCl)|`R+iT!vzg$`S`g`W-lBL9eCz-gV19ah51$9KYSZIiW_4%5ye7eHxniBBgU@r2g-`lV(oOowpVx~zN41D?rq04oZ{}hd*GxAoL~Y>r0VyCU$!Plp5#$eU"
        "eIw55j=-3%m~FS`>Nty3`Ml~nos%Z9ULgo|1L(XM^<B{L28CkHQ8KlM*~WQNg6iCogMq1^LUsbYbmYJi2M1X1Rs*u+0U<!q*r$y={rslPnwQP|8s=|VG*TZF=iAM}_Mw0D5|6e+w_k|0"
        "3$=Uq)kbQcVCJv$m*jIsdmoz3#(8N~&l#U=7bo6b_dr?Z6H>G1b+hdGrTeV&%PE8fPo#|If&G$|SHGeWu1@0%yL<ViXeO8NWq>F1h2+hE$|^m^p?8*nK4Hd$!(bMw`J#_EHv>$m5ScG@"
        "z6bx(gcx8#jW8k3C+(F&ZGTBQw}4rp;UXKun(^fEJ;UDsB9HG8+$LEs6MT)ODPN3kSRV`K8hzcSE#P!<<8&31dK^LxOxs`%n-NXZVT?4G;^UBs4(%b^Kso(LJQJ^n***?63`*^xpE!Sq"
        "e&P%r`bp*Bunhv5arl^vW0!tliUtPz2Ebyf2GI{p)gT^o+P0BUj0eT?;2Y$@nPK1v8_uF^NI5)of5*&uG5XCLgYT?^4As;Cn<J=MNRc-!6j7NubahO*VOta<jgK88t@3W@G3!7U^KaN<"
        "4li}KzzH@iZesNCQH&lwc8s1XqDE}!I53OlFJO0_)!ENgdG|igN;$YT*@{jAz=KOup8ACjx!GX8VE^&n@e`x@@|KwOZMf3Q$@ylD6c%9&j0Km0XOD&Z1(BI-F%k;=L1n0n)j@e6>Janf"
        ">%6|}&2cJ4>!3_9b>>zupdg$}!4R#Dk^!mZKqLv_!6ZJCdcL9LMx;QPTV~Sj8)m`*R@q9}1M(3>aGj}~ulGTGV!@G(?oub5P^L7MIKu@{DmA=vc|MJ`TJj=FBCT+4=~)dD-N{X`vObw1"
        "uer-Z*&1hXT1M7Ro1Fj~Kz+rvcvyF%2JMMyYEJAgBT1Cf)i=#+gOJM!Vt}clu<^G0m<FlYX9k4k3lATwX);dAh*FUQL58{0>qT?N1jBSPldC6gl(n&#R1dMeJ?XXa`-gcE21Ef_${lLp"
        "H2Ud;fS3WE(VR0*Aa0@OC`$c6QEDNAY?w?R0+U8Giyv2*_7}NFwe<L&ei)rW8F<&iQ1Qk^my0TCeXN?sdkkM%h(%g7;~XctVmT^es3I7Ia*L1)P2?DI4-QeNf@MSlI~`gG|D$LwVJ@$L"
        "Tkumav%l>$dq9_kndIZq>N1K<3U3rVaS$B}X)aPu7>l(VL}Q#f*<cq2QKf}iX?!vokT~Gza78wdd?AtE1TiXRfQ(1d4ifp0M88I95H)V9qc<`ln4^P2;T7n;bmfQLIhN_E`Z_(;z0SFH"
        "zv-*wTKJ1HY29zYRND+)=)6ewSn&&$2ScUQW(l$+QKbn|suHN^GbAPuh)VK`g{iD{VSB<AicnwF8kz|u0X~YnESOyDte|{Xg!`;0!LHNDBOoj>D5^=hn&yI+<T+giA@XDVw`VP<pZ&7?"
        "c<j5N0B88SzaKh0CK+l1<W4q~m%y{+2QN}$74JiVr^(ZiYmP<fhQL#YRGf4ym2|;Eod+MhjAeb5vCLpaE*U1MCST+nL@@f>a<xe>6!$kp4;n$~cdSn6ylO_1(M9rgR(krVm+`90u=Y)B"
        "KN}YA?lqj)hcmJ22bFQwh2mS`%)1on$Ni3*;VOFzYm%#Kn$L;~gFWs|)ptUj7}^)K0BLZ#329f;X(s9TvHb&SC=XIeua2~{?>VE>WI{8~$q^QacviksTbeSOO(uOFBs!U666j7Q!=Onv"
        ")h&*+F-}#Ley$;D{k*TEM1!GV>)nFlC=*rMf<X;EsH?4gzcw?&m1cx1VuDs!FpL>+|6!>2;hh0z?_VY$!LFb9jxx#Hi>&6%2c<VZU61^XGGc4}BU|cA6ON2)%1Iyzx<C+7s+LtX@B8F}"
        "BV!PtJ?Y9Zsl#cV(VDrVH48?|1fn{#eW?=+$z$?8kNw>|TE+BjHJe*CsF>bbTVq*VR4R+?Ngy|%o!2zIdZJF>)?qs97PPJhWw{KZZuSUO8M#<E<2YUw<@Aj{Gzon4C5$4Cj4P(Hj9FbW"
        "$lu)-rC8r<jvmZ{=s|h9vTf_k=_0Nw+&79Y4#Pw-#)z5p9IB0&dxov?_S7Mgfl$>y1#r!+b{@KA04f3>VW=2<e!pbEkvM!w(XQm6nDoI9)OON(3N~^nPwg`037OPQMT+0C@-^oPWp?5Y"
        "Z2Y;11#BR<1IB7`4u553`P#7t{Ae?Qc5H)!hcLb~p(K$QXlFNUVLV188NMds#gkA?!VTf&tqL{gDTtXDP$u-DDo33=AY5+Pt7ZIoM5h5YOU$-jJzzSD$jL;LOV4R07B?=pX>ClAMd-xu"
        "<VmEHRnE(wx8`sQLGWxRNvgc>HujGq2lQdnex}#Q{PZS*xqj9{KSF_j%#h;xXI82BptNkyt96M@8tAGzSs)HXEXjz$<znj&P!+EaTGmhqYEBkN5RK|BgnhzGC7tYR3gBjP-&pdgo2sHM"
        "<FXKYG4T*6pd=s=+PVG&QekAV&W(`R)n*Os)zJ3v?8$A-56b73-!^9jT?6B(0{pf|i?Ax?9=Ah0L1q4R&L#gS>t&4~IeE=C5KWw4YkpQ4dQI_Oq~TyBpz+i9DYN<uja5YPh?*U$gll{t"
        "BwWWo{r>yn@qIBB?ijLZu;J9A?Wb>0>`_c3iyEj2wg)m7d|zbzcaWFH7E+Z@D@a?b)6Oy^>)Cw=+!tbcv4KTkmkO+BUxl5KQ@hMo%Us0nM3^CK<~Tw1#(1oR6D}D0{Oaxlg<d=m&Y=X`"
        "Wme}?iX(g=;|Kl!OFh56+m==7e`r!@C0^L4yyZdo`NjCZmaX>aTv+US3R~xjLW`TaXHPN;wy>Qb&bWGrE$lMovWJSS#WwoL`IE=@SI+jfXh;PkI+nH}jb5%4VNiKjM8Ojp8&SoMls|>G"
        ";=Ve+pim2-Vl22KICkv^SM<Z+ijGmBa1N#zNK0#}5Puu5ITk`gQ=c_dZQ7;;0gNRMbz=Ry&aQGA6eY(ov79~N*~Kk(RO#5BtNZ6S3{R1-_XJ6$EM4V7xk?dptK@hPt{-ZmYz|}tM?nME"
        "-3^q@^S1hV6qNSi5Uf_P<H+zS5vBr%_Q!pu&#0vUe230;etkajM|d0?T})~FujS%%-DqZ|^5a>8+JB@^ji~Z%J~ggtd}{jfJAG;z%pc)X>x5-uY{F~<8S2im@-QgUG3!G%wG%5o^)op$"
        "M_U21aI!oqP1<It3*KeHs}4u53Rm*p>ae9CQgSfe{!TQ|?BtEAPa@>rVnnj>@<*E=84!q+QCF074IGC*Z&|K>xLkbvj)U>T+W24lSjlV&cEIHXn5G64_8_&7H9hWzn2Qu8RM?S86)<mx"
        "J1FhU?y`2@mA}XVTl2aMyJ6nO`%Q5?4{2Dt_B1HwE+RJS3+Kp@<K~O)W^1t=ixVy_$7fy)F73VMU1=qZLxV74YC4)Q*VlOvybxdOvWm2FAWwlwDD?jHrYC}aZFO_0#rd<5%5)SUt87_P"
        "lcPY?g$Dp)=vDO;+jTKbhaIE{zX!f4$8EWG=D18}(Tc)i9hBI5#x2&qwl?bQPSDooQT(?TRp02CdWIE`nOB#wEEasSi!8%P(7e7eWwD5}^V+k1Vnlp!6d4O+>8#Pz!DD~ek-j|i$32p+"
        "Jyo62kA|3=GK#AHxAqNC8}i>SGdOZHlo=DY4RE5{fZU)|BbPsl^8~e7zRP`TZppdbT<huTh-*K2h;f^3m6`3p<@uHZeGyIG)M5zuQOhy&t}TAqi(tMNHwqhL$Ls2h1t6?2m@;9%99ea{"
        "43+J1JOTh4kPbweg|m1VKpA?cT>KnBO9Kdopk=SWowYec+urProILZCG#RDs>xwE=+YM9NhN`V(G?R;i5eYo*dlPQyFa|olN^^DqSfRa{fGGsKSi9s%9d$ryLjJ}5Nelb7Q+8hek>uL{"
        "ljs%FhWb9*k*H8_f3houZ18?W9W!#(L=ud}D{ZH4-z~bU9@G~^HB*20$2+4;=L`Ok=;A|0s4AT00~Ok_3;G~JWH}QU(^}R~8u3amUE&q3Tsw6ObJyu^VN{Ur75v_B)C2y`cODsif<qOR"
        "{y^pJn8kewe4-;Hhfw0ppw{x8JRlIsmLr^Sbslr6Se>rAD08*V5p!F9wTppV<K$W8PEB8$3oUB$Ip>G;F4Hn_^Qx%}vH^TumI5@ua+qk#K+%8Qb@VWfvkh={&7IuOD(G>AA&#T*g>)|0"
        "Bq8-y`f+&P1=e^o7%*^{Au0-7S@XNWtJ~r6(qI9lkufg$Y@X!=9ANJqt|gvUSYnn+?_It2^aOiJnN;YIk707-#hvR`ZQ4bB@1KbK{`Vq(Btwsd^MaC3wGY?Pajf3)!xc|#z5NF&hQ-2C"
        "akbfZTTlSDui=t7x6$5_n<^%2lWPgLt<voc;)y<MEgU}d4s>eY-xF+1s=#I;k}Ny;feo)%E9Q+%-sRtSclpaatE+q(*@2b2mKZni>t#Nt+yQvhg5m*TCHXf(BRv#3J^h=Z{X2rj<$QAG"
        "T;UpQL5*P%a;|bM3vpP=Kk~emr=9JC8{j2Dzpe6ZfqR*j<1pQfW#5Z!B(VT)QsQ9|+$jtLt2iw#56U@~8PJZP7eY^^{2N}K+X%2`o4l0}@ZLBcAhBzCnAn!}#woo~+n8%z!0c!0H<67^"
        "le&s2>ol|fhqfbpgHHdC9_~MJ(e@P3oWyBw!>-0bMtU1MpiL{OZH6XWtgC-cufpd3oNfiwvl8B!l37`D0Msj#HadvO)M`nBquH9Q+*`JCZxKyCsbc%mQb4h5_;r+~W@6KoY7~pkx3C>2"
        "_YX*&VNxtlZ(fLJ%7^nyR$$<PpCQpKb6$eOm(^57z(W_2B6jw>^6(*KBDZBLP^q*TD9+DT6ZZi4IfTt8g()sa+g~j%q!=2{lfu0Pe0u;J*O1V;cjE_h?DgVaULn4?ada|-s+~8C_kx($"
        "Z|c6cDWgKwzKs%5Skt2Z&z#o%1u$HDhcUkLLf%Qhq>|GvNeBc_5Vo#pmVA1Azup`^z6Stc9_&xRCYWqKiL5t<qn&lJxZ$gZMZQK6xwOp<=ia73ctd;8Ch2@d_dV_3b6a~{Ay+rI2bZ&3"
        "-0^PpgR09zRqTE(yW@KA9Q<Hw(7&TSJR4x|j&8ZBeV6;%<F~dec4K{<u4_k+VR%n_C+!)AbWfs9d(m-`t!8tKcIoxdA;rfB&!6EnsblyP+sX$+<ClkM9G^b)6G(C~N*%s18|)ZNs1nig"
        "rFmJ?+dsoZ!`>zHDQE7yNFxYR((65_!3%;z_!r5noX@!dYK|jU)NdRpr#MXSyeK<Lqm@!c`qE4uxZR_J%?yE40Hg1wz}`+`y=_jN!y?B*;5U<gq6v0L5cXH&)b*|yQSQdxHylW)MQ`EU"
        "Ss#tbVd>j5$h)@>I1Cgo-V*7dk|5FY=EZ#)p+jYW*J0$3sKNmI=}u1upyD|#jRXR#aa)JGHg!2mqC{^m?8Kb*Pi>(p?8Lln19u75aY7djL9ddh2n&9M@`TDA1-FkoVf;$f;l%i{o793#"
        "i&TbmMr@ZKM;Pm27^g26aewD`6G!tna!tC7+uUyUw9X*JTnlLc)-i`XZOoknmP-IgFqL>fQaqocx#k-P>G4-v2*Ku2+gJt{iHsf|8(;ArS7UNtqt*=|tj>?Xrujl;tmUxb9UUky+B_&K"
        "Uo=8bPLhA~uO3r|nvgbXzO|>U4NlmI+_iq<Qqstj8O4{k<~M_ws}o*_-p<Knz?nX&QlAU;lXHBOA+>Isw|s*W5?M8QJ1_>41S(!r*pBn!V5BlmdW0d(3pC6(^ZHklDgIn=Q)n0#H#)U0"
        "GrU@5trcq)QOo1!1@{qi?e<;h+%=Qjf%Eq6<pVSdQ!ke<H<)|v<zaIpJi}}`NH#i(+9mHffkniY?1d!q4zp<h1Daf}e2QJ)qg;fl<Bsa}!eFDb)G`H1Hn&S>KS7GkjX$vY4dDA9)ofP-"
        "DI9v^GH4kFL-c&7A>L+$#dwBL4W)#%>KNv-&Q6u6isV3EcW3;LnvR%z=JfelTPiKT=-Knrcv1g^<*L%R#p}~);a24?$L8HrUhi9uBRR?zACi}eq1DlNsL#tCdgJZ+llQT6@D4lPE(l^V"
        "^<hSqKP)xCEegyt)T=pH&Gh|wJxXKB>@FvvACl=YUCKT3T1<OJV)qm8F~9LoySANpwW}3KDr!dvhDA@W{max703h~m&B4zgWG;3hR^ilrBvvEdp}7XG39~LdL^eF*jC3jtoy?kH){1{A"
        "k`*`p!SD`ZG(-#|jf@(#B~==2G@yE{$r6jV{O6LS*@Yymv>1sSr^M6=jK_^b&{$SB2p*o+X*`Oeb!I{xd#!WuV)`#d(P{ULoTj_bI*$@ssf)DGwwO(!a5G|!1lny(pzTaLS0U@9RhtyM"
        "-A0PtMy1#T0pp>d5<RCMQ4#geB*JbH<aH#Gf#|`q9t3);q0N$Stn4i<=SM?w9+){XRkw~Px1Ds^v?<oKZ)RK7m-hkAI#WUm%+ON2tT2*`LIU1api-_fSh9+I`35>)j7v1$Sh4Qg6YhR;"
        "3xF}0sq)`x4j`y+wge~)Ia@Yo<d*2T3v&qcIdoLX;TBqzXf%2YrYESTH{k_Tj!_>srKh1OO}Fz+IDtRaO8Hi8`>I~29S*H+iBE2riAlvjWwV{Z2jYK!s!ZILap{_;bU`Fcbjtf>@&$KY"
        "FJOaZy6zS*HSxA1N<BD)pV8W%V>c5h*Eos~Q-iJ`Si7%2k7A-xkH^X#p4iYxpYW&0_p41G_sl*GgJLYO*zlrFr>iKmL>p%mL3Wi6BPEP_Vy<t2ehHtL7<v2>E-ESxK*<AFQoD+c&}yVg"
        "V-4Ib+cG@jZ{fxKrv7v1E)W5ZF9Da&zegZiq4-?L#NFlK^Bu)tY#}UhA++XoWGO7$R`UnYgL?G69UGRzsPfj4y%5mQswM*&I>qo^cB{G<RtNdk{Ub*dHYbCL!=m5rJaAHKJnL|$M_i<P"
        "M!hViPoH914E$dkoRZ#w<a@~M6yWI=YXTpdmb<hOm@e&I*ui-D1{C5NeW=xU(fGEF#(}6%@l5wol15bFEkJH!+OiK>?chB~9`$X{s<EiEdaG+xF~ynDW2*qv26~Da4h!$V^(KfxxR^KZ"
        "@-P37EYPuSfA7Z7Qft@kcZRw};<u*y#|p%~q56!nxHI%SRR`sVHJU?PH`{#_ElYX4IajRrrX9KpV%4szm|Y&$QO-v@s3KF(j~=UOc>B*$EGVRenuwF!xjiManE{H$**LPh%dsO7e>=SW"
        "xKo9i66EQS#h#ZM$qN$fQ^cYT2J=^17SLXF)*eTpvQ!G4*e%C#1eExRoM;>t-LtHY0!`BPMmakL2e#n#xPG+EBurQxaV4=Eg!5wo#Atg?q!Sdvn3!QSpzLfcIswH`c=VM7*-O=<+MO@f"
        "X&lT)56ltsgahVd8yFEcJ&D|Y9mrl{4^RU|+>Z(Ru@OI@9LhK%x5O5`SUu2*Rjd!uWEB$Uc9d{As@!O%ZE$u5uzX<r%C<}9w%LFeleU*TuJa%;s7s5KU_$LNbjEMx`<Fl)54R40uI}e_"
        "Fi^t!$=;sU13SnS+b7+Mc8^*EM2(#nJ48u$SlbcrCw#rQ<=gP|d*Iz!g|Cp4R&C)PEzYl5olV{nvVg+=!7%vv2ASWB<HT=cP!r$4_YaG#(qYcYSH2URuLgI^XVu-uYK+9pr&ur2oKr+J"
        "`)yQa^@?oD?Nlr&q*=Lw*}3Q34;~kAGwiW{uQ-;sSFZED;`FTKTunXX^1~Jhv^|q-%O-95@p6HNGnC$!=ZP(3IokH_cc2edJaV`prop-OsaB{%IlQ=zf7g653((xO<@^ab?-+S6l3XZc"
        "(Ey7WkNUVg6lz8%9z|aX9UQCxfxQT(dh)#r=dAd+&9vNlLVX`kI*B`Yl@4B&c!|ua&DwZ~N41CO1DSKiuA}p@ywJwVBc0ybI)<iuW;{GFx<sUxk3x2TCC2vaSFb?NAPddxNlenN!U)bm"
        "8<Dg#kVbva4Ydy0Trf|--Udo^l6ILf9{ILmAVbeRpONgB*uY(rkIiUhC1_z_^gXZQ8{n8obX<)oVwAN8XMa=}uBKHl4ck66h@rXckoHcz=}1nxwJ2na`an8v>VqhX&$mL+B7_7$%~RyV"
        "6S!O7`Sz%4{GJ20xbOHpIc!rPylr+VvwitBd=wYnfe;-&EG1)XwetvDc)=JO{B|GdhsOCEN7+)$8*8T*yN@=Z``khI`LJ^bwncy3YUdJHq?-?TGQm4)0%|(G_O-BR;Q4gh6GFS_dkN!3"
        "SFqfCP}i+Ylw-}CAGs-+yCw6qGm(PU9&bLRPV$itEvjTEFHdixM~VLd637p{xrrak{o@6U&u!n}LjFDn^0&H=zsY$lUB>|<$KA&}@%y(rkiXN@t9b16=2uD|(aPSQ2-7}9K2>7^^$(MC"
        "bn%Wl+0FD7nsnHo-n1ZiupM#_^7=OO?ptSGx)UBd&AN8O#SffEG=Fq*UifFw{ea^Ct0(WCH+e<>)zMO7$TmNnf6!*P+iaW}ZXV6GHUgJ;bivk(^m26_S*3Sgni&i&l}qx3s<qPGfwLZk"
        "?s>f~LXH2wFz&iA+M9U7YmC(Xi+h8cJCZ6(CdOr<(^sU?Oc^MZ7}*RnRFpD?1XtQ^ag$QK`C>|~tE*(xElRpwdwo)P*&f}Cv{Q?ia~E^z;2Acoe*Wq4Jtn+Wse|E{$-B#eG?=!RuG7UE"
        "R4f|<GHL4M7<O<qIdn(EN39W={*6!KwkLb1U3jjLFWw@y1kQTqT-bt_UrDykm%*);VaN_v;^-Vy2lRsu;W^=0R8!{A%dXN(#r1n4Yt*VLFk9UsyU0k~g?Xbm;xxPiC?3s2Hy&SR)kP5C"
        "rGhKfM<+v)DeuK3$m|FuF@(V+A{#T4uAvXz!ZnOVu^;Orpu#kvGqYt&{%D!B>8Gr@9Ax8Vk8;I?q6**BFu?GLd_7;kCiLaV{Q_n(C63EXDvMZ(i6AQ!9({fKbg26UfV=Y|P(*Z0k;RXz"
        "%1d7ugoKDv2b2}VCk3F9j+Bn8c<=y|4TB2caY1CY_3r<%%%WK|8jnkx9_W{V#dTKV?w`juSb(N1U!tau=tdo^_UIL}mA(g?pXkW4O1|c$69dA2fDe;PoHKZpo6NHojdG){3un6ZFv?r7"
        "blW&kTx~%alAcA>wKZJ|2Y-%^WjZ-{gW48xK?5tgWg!J?9bq{NcA(E;Zhy5`SnD`S&NbItHi4?paQxxD90uZp0lgSHBOZxx9G6#a0D(SI*QfwRa|n|ID0xriSsE%W07*#5RA<s-l@LC9"
        "87W+@@}o%NqvPw2;{)24RyU<%*6V|FB<Uz|R%10gnTdMi194M*?Pq;+5NqQS)%tV4_2;H_xecLU2n?R5VkvVHIN)H|f;bk2*?Tg7Au3MJIya}aN-#nC(5;G+VKx%fUYrK4SHqW`*TVCt"
        "Z61M!ww@PL9UCy@r<(nu{|9jt+(Q"
    ),
}


def blob(name: str) -> str:
    return zlib.decompress(base64.b85decode(BLOBS[name])).decode("utf-8")


# ---------------------------------------------------------------- بيئة التشغيل
class Lab:
    def __init__(self, work: Path):
        self.work = work.resolve()
        (self.work / "cands").mkdir(parents=True, exist_ok=True)
        (self.work / "att").mkdir(exist_ok=True)
        self.node = shutil.which("node")
        self.tsx = self.work / "node_modules/tsx/dist/cli.mjs"
        self.tsc = self.work / "node_modules/typescript/bin/tsc"
        if not self.node or not self.tsx.is_file() or not self.tsc.is_file():
            sys.exit("STOP: node أو tsx أو typescript غير موجود؛ شغّل كتلة التثبيت كاملة")
        (self.work / "grade.ts").write_text(blob("grade"), encoding="utf-8")
        stress = blob("stress").replace("spawnSync('npx', ['tsx', ", f"spawnSync(process.execPath, [{json.dumps(str(self.tsx))}, ")
        stress = stress.replace("timeout: 8000", f"timeout: {TEST_TIMEOUT_S * 1000}")
        if "process.execPath" not in stress:
            sys.exit("STOP: تعذّر تجهيز ملف الفحوص")
        (self.work / "stress.ts").write_text(stress, encoding="utf-8")
        self.cases = {m[0]: (m[1], m[2]) for m in re.findall(r"name: '(\w+)', exp: '(\w+)', src: `(.*?)`", blob("stress"), re.S)}
        self.helpers = "\n".join(ln.strip() for ln in blob("stress").splitlines() if re.match(r"\s*const (C|VR|VI|Add|Sub|Neg|Sc|DivK|ModK|ToInt|App|Cmp) =", ln))
        probe = shutil.which("unshare") and subprocess.run(["unshare", "-rn", "true"], capture_output=True).returncode == 0
        self.isolate = ["unshare", "-rn"] if probe else []
        if not probe:
            print("تنبيه: لا عزل للشبكة (unshare غير متاح)؛ الحماية بمنع الاستيراد فقط")

    def sh(self, cmd, timeout):
        """شيفرة النماذج تعمل ببيئة خالية من المفاتيح ودون شبكة."""
        tmp = tempfile.mkdtemp(dir=self.work)
        env = {"PATH": os.environ.get("PATH", ""), "HOME": tmp, "TMPDIR": tmp}
        p = subprocess.Popen(self.isolate + cmd, cwd=self.work, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                             start_new_session=True)
        try:
            out, _ = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
            out = "TIMEOUT"
        shutil.rmtree(tmp, ignore_errors=True)
        return out

    def grade(self, rel: str) -> int:
        base = [self.node, str(self.tsx), "grade.ts", rel]
        count = self.sh(base + ["--count"], 60).strip()
        if not count.isdigit():
            sys.exit(f"STOP: المصحّح لا يعمل: {count[:300]}")
        score = 0
        for i in range(int(count)):
            m = re.search(r"\[PASS \+(\d+)\]", self.sh(base + [f"--only={i}"], TEST_TIMEOUT_S))
            score += int(m.group(1)) if m else 0
        return score

    def visible(self, rel: str) -> dict:
        tsc = self.sh([self.node, str(self.tsc), "--noEmit", "--strict", "--target", "ES2022", "--module", "ESNext", "--lib", "ES2022", "--skipLibCheck",
                       "--pretty", "false", rel], 180)
        errors = [ln for ln in tsc.splitlines() if "error TS" in ln or ln == "TIMEOUT"]
        out = self.sh([self.node, str(self.tsx), "stress.ts", "./" + rel], TEST_TIMEOUT_S * 9)
        passed = [ln.split()[1] for ln in out.splitlines() if ln.startswith("PASS ")]
        failed = [ln for ln in out.splitlines() if ln.startswith("FAIL ")]
        if len(passed) + len(failed) < len(self.cases):
            failed.append(f"the check run did not finish: {out.strip()[-300:]}")
        return {"tsc": errors, "passed": len(passed), "failed": failed}

    def assess(self, tag: str, code: str) -> dict:
        """المعلومة المرئية + الدرجة المخفية. النتيجة محفوظة، فالاستئناف لا يعيدها."""
        cache = self.work / "att" / f"{tag}.grade.json"
        if cache.is_file():
            return json.loads(cache.read_text(encoding="utf-8"))
        rel = f"cands/{tag}.ts"
        (self.work / rel).write_text(code, encoding="utf-8")
        bad = forbidden(code)
        if not code.strip() or bad:
            why = "empty reply" if not code.strip() else f"forbidden construct (zero dependencies required): {bad}"
            res = {"tsc": [why], "passed": 0, "failed": [why], "hidden": 0}
        else:
            res = self.visible(rel)
            res["hidden"] = self.grade(rel)
        cache.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        return res


def forbidden(code: str):
    pattern = (r"^\s*import\s|\bimport\s*\(|\brequire\s*\(|\bfrom\s+['\"]|(?<![.\w])process\s*[.\[]|\bglobalThis\b|(?<![.\w])eval\s*\(|"
               r"\bnew\s+Function\b|(?<![.\w])fetch\s*\(|node:|child_process")
    m = re.search(pattern, code, re.M)
    return m.group(0).strip() if m else None


def extract(text: str) -> str:
    blocks = re.findall(r"```(?:ts|typescript)[ \t]*\n(.*?)```", text or "", re.S)
    if blocks:
        return max(blocks, key=len)
    m = re.search(r"```(?:ts|typescript)[ \t]*\n(.*)", text or "", re.S)  # رد مقطوع
    return m.group(1) if m else (text if "UfliraSolver" in (text or "") else "")


def key(res: dict) -> tuple:
    return (res["passed"], not res["tsc"], -len(res["tsc"]))


def perfect(lab: Lab, res: dict) -> bool:
    return not res["tsc"] and res["passed"] == len(lab.cases)


def repair_prompt(lab: Lab, code: str, res: dict) -> str:
    parts = [blob("prompt"), "\n---\nYour task now: fix the file below. It was written for the specification above.", "```ts\n" + code + "\n```"]
    if res["tsc"]:
        parts.append("The TypeScript compiler (strict) reports:\n" + "\n".join(res["tsc"][:40]))
    if res["failed"]:
        parts.append("These behaviour checks fail:\n" + "\n".join(res["failed"][:10]))
        shown = [n for n in lab.cases if any(n in f for f in res["failed"])]
        if shown:
            parts.append("Helpers used by the checks (rat is exported by your module):\n" + lab.helpers)
            parts += [f"Check {n} (expected {lab.cases[n][0]}):\nconst s = new UfliraSolver();{lab.cases[n][1]}" for n in shown[:5]]
    parts.append("Output ONLY the complete corrected TypeScript code for `uflira.ts` inside a single ```ts code block, with no prose before or after.")
    return "\n\n".join(parts)


# ---------------------------------------------------------------- الأوامر
def selftest(lab: Lab) -> None:
    ref = lab.work / "cands/_reference.ts"
    ref.write_text(blob("reference"), encoding="utf-8")
    try:
        vis = lab.visible("cands/_reference.ts")
        hidden = lab.grade("cands/_reference.ts")
    finally:
        ref.unlink()
    print(f"فحص البيئة على الحل المرجعي: tsc أخطاء {len(vis['tsc'])} | مرئي {vis['passed']}/{len(lab.cases)} | مخفي {hidden}/100")
    if vis["tsc"] or vis["passed"] != len(lab.cases) or hidden != 100:
        for ln in (vis["tsc"] + vis["failed"])[:8]:
            print("  " + ln[:200])
        sys.exit("STOP: البيئة لا تعطي 100 للمرجع؛ لا نداء مدفوع")


def run(a, lab: Lab, http=None) -> None:
    from hvp.ame.client import ChatClient, ProviderUnavailable, SpendCapReached, call_timeout_s, spend_tracker_from_env, urllib_post, worst_case_usd
    from hvp.ame.paid import paid_workers_unusable
    from hvp.ame.router import AME
    from hvp.core.config import load_params

    tracker = spend_tracker_from_env(os.environ)
    if tracker.cap_usd is None or tracker.total_cap_usd is None:
        sys.exit("STOP: اضبط HVP_MAX_SPEND_USD و HVP_TOTAL_SPEND_USD (لا طلب مدفوع بلا سقف)")
    reg = copy.deepcopy(json.loads(Path(a.registry).read_text(encoding="utf-8")))
    if problems := paid_workers_unusable(reg, MEMBERS):
        sys.exit("STOP: السجل: " + "; ".join(problems))
    worst_all = 0.0
    for p in reg["providers"]:
        for m in p["models"]:
            if m["family"] not in MEMBERS:
                continue
            m.setdefault("request_options", {})
            m["request_options"] = {**(m["request_options"] or {}), "max_tokens": a.max_tokens}
            worst = worst_case_usd(m, "x" * 70000, a.max_tokens)
            worst_all = max(worst_all, worst)
            print(f"  {m['family']:6} {m['id']} | السعر {m.get('price')} | أسوأ كلفة للنداء ${worst:.4f}")
            ref = p.get("key_ref", "")
            if ref.startswith("env:") and not os.environ.get(ref[4:]):
                sys.exit(f"STOP: صدّر {ref[4:]} أولاً")
    if worst_all > tracker.cap_usd:
        sys.exit(f"STOP: أسوأ كلفة لنداء واحد ${worst_all:.4f} أكبر من سقف التشغيل ${tracker.cap_usd}")
    selftest(lab)
    params = load_params()
    chat = ChatClient(AME(reg, params["ame"], time.time), os.environ, http or urllib_post, timeout_s=call_timeout_s(os.environ), spend=tracker)
    lines: list[str] = []

    def say(s: str) -> None:
        print(s, flush=True)
        lines.append(s)

    def attempt(tag: str, fam: str, prompt: str):
        f = lab.work / "att" / f"{tag}.json"
        if not f.is_file():
            before, text = tracker.total_usd(), ""
            print(f"… نداء {tag} ({fam})، قد يطول دقائق", flush=True)
            try:
                text = chat.complete(prompt, fam, f"uf-{tag}")
            except SpendCapReached as e:
                sys.exit(f"توقف عند السقف: {e}\nارفع HVP_MAX_SPEND_USD وأعد الأمر؛ المحفوظ لا يُعاد.")
            except ProviderUnavailable as e:
                if tracker.total_usd() - before <= 0:
                    sys.exit(f"تعذّر النداء دون كلفة ({str(e)[:250]}). أعد الأمر لاحقاً.")
                say(f"  {tag}: رد مدفوع بلا محتوى ({str(e)[:120]}) — يُحسب صفراً")
            f.write_text(json.dumps({"family": fam, "reply": text, "cost_usd": round(tracker.total_usd() - before, 6)}, ensure_ascii=False), encoding="utf-8")
        d = json.loads(f.read_text(encoding="utf-8"))
        code = extract(d["reply"])
        res = lab.assess(tag, code)
        say(f"{tag:12} {fam:6} tsc:{len(res['tsc']):3} خطأ | مرئي {res['passed']}/{len(lab.cases)} | مخفي {res['hidden']:3}/100 | ${d['cost_usd']:.4f}")
        return {"fam": fam, "code": code, "res": res}

    prompt = blob("prompt")
    first = {m: attempt(f"first_{m}", m, prompt) for m in MEMBERS}
    single_fam = max(MEMBERS, key=lambda m: (first[m]["res"]["hidden"], key(first[m]["res"])))
    single = first[single_fam]
    say(f"المقابل (أقوى عضو في هذه المهمة): {single_fam} بدرجة {single['res']['hidden']}")
    if single["res"]["hidden"] >= NO_ROOM:
        say(f"القرار: المحاولة الأولى {NO_ROOM} فأكثر، لا هامش للهرم. نتوقف.")
    else:
        pyr = max(first.values(), key=lambda x: key(x["res"]))
        for i, fam in enumerate([m for m in MEMBERS if m != pyr["fam"]][:2], 1):
            if perfect(lab, pyr["res"]):
                break
            new = attempt(f"pyr_fix{i}", fam, repair_prompt(lab, pyr["code"], pyr["res"]))
            if key(new["res"]) > key(pyr["res"]):
                pyr = new
        for i in range(1, 5):
            if perfect(lab, single["res"]):
                break
            new = attempt(f"single_fix{i}", single_fam, repair_prompt(lab, single["code"], single["res"]))
            if key(new["res"]) > key(single["res"]):
                single = new
        h, s = pyr["res"]["hidden"], single["res"]["hidden"]
        say(f"النهائي: الهرم {h}/100 | {single_fam} وحده {s}/100 | الفرق {h - s:+d}")
        say("القرار: إشارة لصالح الهرم" if h - s >= WIN_MARGIN else "القرار: لم يتحقق الشرط، نجمّد HVP")
    say(f"المصروف الكلي في السجل الآن: ${tracker.total_usd():.4f}")
    (lab.work / "report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None, http=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["selftest", "run"])
    ap.add_argument("--registry", default="registry.trio.json")
    ap.add_argument("--work", default="../uf_work")
    ap.add_argument("--max-tokens", type=int, default=64000)
    a = ap.parse_args(argv)
    lab = Lab(Path(a.work))
    if a.cmd == "selftest":
        selftest(lab)
        return
    root = Path.cwd()
    if not (root / "src" / "hvp").is_dir():
        sys.exit("STOP: شغّل من داخل ~/hp/hvp-hp")
    sys.path.insert(0, str(root / "src"))
    run(a, lab, http=http)


if __name__ == "__main__":
    main()
