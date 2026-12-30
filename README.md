![:name](https://moe-counter.glitch.me/get/@muzi-pixiv_Crawler?theme=rule34)

# pixiv_Crawler

## 首先填充cookies(没填充无法运行)

进入pixiv网址<https://www.pixiv.net/>，然后登陆你自己的账号。

F12打开开发者模式，点击网络，在最上面的www.pixiv.net往下滑动。

我这里cookie截图只截看一部分，完整的cookie会很长，全部复制就行了。
![](src/img_5.png)

![](src/img_4.png)
把cookie复制到download.py里第11行 headers 的 'Cookie' 后面的引号里。
---

### 运行pixiv_Crawler，会出现提示让你输入三种下载模式。

## 第一种：下载排行榜

注意不要输错字了。输入页数是下载的个数，如图输入3，会下载排行榜前3*50=150位的图。

下载后按照 排行榜排名进行排序1，2，3这样。
![](src/img.png)

## 第二种：下载画师主页

输入的主页号的意思就是进行画师主页，url中的有一段数字。应该不难找，就不上图了。

会下载画师的全部作品，排序按作画id默认排序就行。
![](src/img_1.png)

## 第三种：下载作个人主页最近的更新

懒虫用的，比如我。

![](src/img_2.png)

---

## 其他说明：
1. 图片名称中的数字就是作品id，id越大代表图片越新(时间)
2. 想要查找下载图片出处时，只需要把作品添加到下面的url后面就可以去到原图片出处了。
>https://www.pixiv.net/artworks/ 如 https://www.pixiv.net/artworks/89937761
3. 多线程报错问题(比如下面这样的)，由于在学校的时候网速很快没有出现这种错误。但是回家后网速跟不上下载速度导致报错。
> Max retries exceeded with url: /ajax/illust/115963059/pages?lang=zh (Caused by SSLError(SSLEOFError(8, 'EOF occurred in violation of protocol (_ssl.c:992)')))
>
> 程序遇到网络错误会自动重试。如果仍然频繁报错，可以在 download.py 里调小 DEFAULT_MAX_WORKERS（同时下载的图片数，默认5），或调大各 crawler_ 函数的 request_interval 默认值（每个作品之间的间隔秒数，默认0.5）。
>>![](src/img_6.png)

4. 运行结束后会显示成功、跳过和失败的数量。已经下载过的图片会自动跳过，失败的图片重新运行一次就会补下。
5. download_1.py和download.py使用同一套下载逻辑，只是默认同时下载10张。建议还是使用download.py进行下载。
