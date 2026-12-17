//
//  EnpuRtcManager.h
//  恩普内部通信（方案B · 雾光淡蓝）iOS 原生 1v1 WebRTC 音视频通话管理器
//

#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>

@protocol WKConversationContext;

NS_ASSUME_NONNULL_BEGIN

typedef NS_ENUM(NSInteger, EnpuRtcCallState) {
    EnpuRtcCallStateIdle = 0,
    EnpuRtcCallStateCalling,
    EnpuRtcCallStateIncoming,
    EnpuRtcCallStateConnecting,
    EnpuRtcCallStateConnected,
};

@interface EnpuRtcManager : NSObject

+ (instancetype)shared;

/// 在 AppDelegate didFinishLaunchingWithOptions 中调用，注册单聊通话入口并启动信令监听
- (void)start;

/// 从单聊会话上下文发起语音或视频通话
- (void)startCallWithContext:(id<WKConversationContext>)context isVideo:(BOOL)isVideo;

/// 当前通话状态
@property (nonatomic, assign, readonly) EnpuRtcCallState callState;

@end

NS_ASSUME_NONNULL_END
