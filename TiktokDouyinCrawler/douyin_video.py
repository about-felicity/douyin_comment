# -*- coding: utf-8 -*-
from utils.common_utils import CommonUtils
import copy
import json
import requests
from urllib.parse import urlparse, parse_qs
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

class DyComment:

    def __init__(self):
        self.common_utils = CommonUtils()
        self.base_headers = {
            'sec-ch-ua': '"Google Chrome";v="123", "Not:A-Brand";v="8", "Chromium";v="123"',
            'Accept': 'application/json, text/plain, */*',
            'sec-ch-ua-mobile': '?0',
            'User-Agent': self.common_utils.user_agent,
            'sec-ch-ua-platform': '"Windows"',
            'Sec-Fetch-Site': 'same-origin',
            'Sec-Fetch-Mode': 'cors',
            'Sec-Fetch-Dest': 'empty',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
        }

    def _extract_aweme_id(self, req_url):
        """从各种格式的抖音链接中提取 aweme_id"""
        if 'modal_id' in req_url:
            return parse_qs(urlparse(req_url).query).get('modal_id')[0]
        path = urlparse(req_url).path
        if '/video/' in path:
            return path.split('/video/')[-1].split('/')[0]
        return path.split('/')[-1]

    def get_video_info(self, req_url):
        """
        获取视频基础信息
        :param req_url: 视频链接，支持 modal_id 格式和 /video/xxx 格式
        """
        aweme_id = self._extract_aweme_id(req_url)
        referer_url = f"https://www.douyin.com/video/{aweme_id}"

        ms_token = self.common_utils.get_ms_token()
        ttwid_str, webid, verify_fp = self.common_utils.get_ttwid_webid(referer_url)
        print(f"✅ 获取 verify_fp: {verify_fp}")

        # 固定的 verifyFp（从真实请求中抓取）
        # verify_fp = "verify_mocnu4iy_eiTys5wR_9asW_4W0S_Bndh_Ch8GwnrnBSiw

        req_url_api = (
            f"https://www.douyin.com/aweme/v1/web/aweme/detail/"
            f"?device_platform=webapp&aid=6383&channel=channel_pc_web"
            f"&aweme_id={aweme_id}"
            f"&update_version_code=170400&pc_client_type=1"
            f"&version_code=170400&version_name=17.4.0"
            f"&cookie_enabled=true&screen_width=1920&screen_height=1080"
            f"&browser_language=zh-CN&browser_platform=Win32"
            f"&browser_name=Chrome&browser_version=123.0.0.0"
            f"&browser_online=true&engine_name=Blink&engine_version=123.0.0.0"
            f"&os_name=Windows&os_version=10&cpu_core_num=16&device_memory=8"
            f"&platform=PC&downlink=10&effective_type=4g&round_trip_time=50"
            f"&webid={webid}"
            f"&verifyFp={verify_fp}&fp={verify_fp}"
            f"&msToken={ms_token}"
        )

        headers = copy.deepcopy(self.base_headers)
        headers['Referer'] = referer_url
        headers['Cookie'] = f'ttwid={ttwid_str};'

        # 用 a_bogus 签名
        abogus = self.common_utils.get_abogus(req_url_api, self.common_utils.user_agent)
        url = req_url_api + "&a_bogus=" + abogus

        response = requests.get(url, headers=headers, verify=False, timeout=10)
        print(f"响应状态码: {response.status_code}")
        print(f"响应长度: {len(response.content)}")
        print(f"响应内容: {response.text[:500]}")

        if not response.text:
            print("❌ 获取失败，返回为空")
            return None

        data = response.json()
        detail = data.get('aweme_detail')

        if not detail:
            print(f"❌ 未获取到视频详情: {data}")
            return None

        # 提取关键信息
        author = detail.get('author') or {}
        stats = detail.get('statistics') or {}
        video = detail.get('video') or {}

        play_addr = video.get('play_addr') or {}
        video_url = (play_addr.get('url_list') or [''])[0]

        cover = video.get('cover') or {}
        cover_url = (cover.get('url_list') or [''])[0]

        topics = [
            item['hashtag_name']
            for item in (detail.get('text_extra') or [])
            if isinstance(item, dict) and item.get('hashtag_name')
        ]

        info = {
            'aweme_id':      detail.get('aweme_id'),
            'title':         detail.get('desc', ''),
            'topics':        topics,
            'create_time':   detail.get('create_time'),
            'digg_count':    stats.get('digg_count', 0),
            'comment_count': stats.get('comment_count', 0),
            'collect_count': stats.get('collect_count', 0),
            'share_count':   stats.get('share_count', 0),
            'play_count':    stats.get('play_count', 0),
            'video_url':     video_url,
            'cover_url':     cover_url,
            'nickname':      author.get('nickname', ''),
            'uid':           author.get('uid', ''),
            'sec_uid':       author.get('sec_uid', ''),
            'follower_count':author.get('follower_count', 0),
        }
        
        print(f"✅ 获取成功：{info['nickname']} - {info['title'][:30]}")
        print(f"   播放: {info['play_count']} | 点赞: {info['digg_count']} | 评论: {info['comment_count']} | 收藏: {info['collect_count']} | 分享: {info['share_count']}")
        return info

    def get_comment_list(self, req_url):
        if 'modal_id' in req_url:
            aweme_id = parse_qs(urlparse(req_url).query).get('modal_id')[0]
        else:
            aweme_id = urlparse(req_url).path.split("/")[-1]

        referer_url = f"https://www.douyin.com/discover?modal_id={aweme_id}"
        ms_token = self.common_utils.get_ms_token()
        ttwid_str, webid = self.common_utils.get_ttwid_webid(referer_url)

        verify_fp = "verify_lwg2oa43_Ga6DRjOO_v2cd_4NL7_AHTp_qMKyKlDdoqra"

        comment_list_req_url = (
            f"https://www.douyin.com/aweme/v1/web/comment/list/"
            f"?device_platform=webapp&aid=6383&channel=channel_pc_web"
            f"&aweme_id={aweme_id}&cursor=0&count=20&item_type=0"
            f"&insert_ids=&whale_cut_token=&cut_version=1&rcFT="
            f"&update_version_code=170400&pc_client_type=1"
            f"&version_code=170400&version_name=17.4.0"
            f"&cookie_enabled=true&screen_width=1920&screen_height=1080"
            f"&browser_language=zh-CN&browser_platform=Win32"
            f"&browser_name=Chrome&browser_version=123.0.0.0"
            f"&browser_online=true&engine_name=Blink&engine_version=123.0.0.0"
            f"&os_name=Windows&os_version=10&cpu_core_num=16&device_memory=8"
            f"&platform=PC&downlink=10&effective_type=4g&round_trip_time=50"
            f"&webid={webid}"
            f"&verifyFp={verify_fp}&fp={verify_fp}"
            f"&msToken={ms_token}"
        )

        headers = copy.deepcopy(self.base_headers)
        headers['Referer'] = referer_url
        headers['Cookie'] = f'ttwid={ttwid_str};'

        abogus = self.common_utils.get_abogus(comment_list_req_url, self.common_utils.user_agent)
        url = comment_list_req_url + "&a_bogus=" + abogus

        response = requests.get(url, headers=headers, verify=False, timeout=3)

        if response.text:
            req_json = response.json()
            total = req_json.get('total')
            comments = req_json.get('comments')
            if comments:
                for comment_item in comments:
                    print(f"爬取成功：{comment_item.get('user').get('nickname')}：{comment_item.get('text')}")
            else:
                print(f"爬取结束：评论数={total}")
        else:
            print("爬取失败或没有评论")


if __name__ == '__main__':
    dy = DyComment()

    # 获取视频信息
    video_url = "https://www.douyin.com/video/7258913772092296485"
    dy.get_video_info(video_url)

    print()

    # 获取评论
    comment_url = "https://www.douyin.com/discover?modal_id=7258913772092296485"
    dy.get_comment_list(comment_url)