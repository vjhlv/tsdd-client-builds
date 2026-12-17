//
//  EnpuOaManager.h
//  恩普内部通信（方案B · 雾光淡蓝）iOS 原生审批工作台与企业组织架构桥接管理器
//

#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>

NS_ASSUME_NONNULL_BEGIN

@interface EnpuOaManager : NSObject

+ (instancetype)shared;

/// 在 AppDelegate didFinishLaunchingWithOptions 中调用，注册工作台/组织架构多处原生入口并同步待办角标
- (void)start;

/// 打开免登 OA 视图控制器（tab: @"approval" | @"org"，instanceId > 0 时直达审批单详情）
- (void)presentWorkspaceWithTab:(NSString *)tab instanceId:(NSInteger)instanceId;

/// 主动向服务端拉取 /v1/oa/auth/me 刷新待办红点数量
- (void)refreshBadgeFromServer;

/// 当前待处理审批红点数量
@property (nonatomic, assign, readonly) NSInteger pendingBadgeCount;

@end

NS_ASSUME_NONNULL_END
