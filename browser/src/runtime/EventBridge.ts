import {
  ClientActionAdapter,
  EventDispatchResult,
  InterimStateEvent,
  NavigationTarget,
  ServiceBridgeAdapter,
} from "../types";
import { ViewStateStore } from "./ViewStateStore";

export class EventBridge {
  private serviceBridge?: ServiceBridgeAdapter;
  private viewStateStore: ViewStateStore;
  private spaceId: string;
  private getSnapshotId: () => string;
  private getRoutePath: () => string;
  private contractVersion: string;

  constructor(
    viewStateStore: ViewStateStore,
    spaceId: string,
    contractVersion: string,
    getSnapshotId: () => string,
    serviceBridge?: ServiceBridgeAdapter,
    _clientActionAdapter?: ClientActionAdapter,
    getRoutePath?: () => string
  ) {
    this.viewStateStore = viewStateStore;
    this.spaceId = spaceId;
    this.contractVersion = contractVersion;
    this.getSnapshotId = getSnapshotId;
    this.serviceBridge = serviceBridge;
    this.getRoutePath = getRoutePath ?? (() => "/");
  }

  public async triggerAction(
    componentId: string,
    eventName: string,
    parameters: Record<string, any> = {},
    componentContextMap: Record<string, any> = {},
    requestId?: string,
    originatedFromUserGesture = false,
    onState?: (event: InterimStateEvent) => void
  ): Promise<EventDispatchResult> {
    const safeRequestId = requestId ?? this.createRequestId();
    if (!this.serviceBridge) {
      return {
        requestId: safeRequestId,
        isSuccess: false,
        structuredError: {
          code: "NO_SERVICE_BRIDGE",
          message: `No service bridge configured for ${eventName}`,
          contractVersion: this.contractVersion,
        },
        fallbackActionList: [{ type: "PARTIAL_DEGRADATION" }],
      };
    }

    try {
      const response = await this.serviceBridge.call({
        spaceId: this.spaceId,
        methodName: eventName,
        inputParameters: parameters,
        currentComponentId: componentId,
        currentSnapshotId: this.getSnapshotId(),
        componentContextMap,
        originatedFromUserGesture,
        route: this.getRoutePath(),
      }, onState);

      if (!response.isSuccess) {
        return {
          requestId: safeRequestId,
          isSuccess: false,
          structuredError: response.structuredError,
          fallbackActionList: response.fallbackActionList ?? [],
          streamed: response.streamed,
          reconciledState: response.reconciledState,
          stateUpdate: response.reconciledState
            ? (response.statePatch ?? response.returnData)
            : undefined,
          stateRemovedKeys: response.stateRemovedKeys,
          dataVersion: response.dataVersion,
          route: response.route,
          stateVersion: response.stateVersion,
        };
      }

      const clientActions = response.clientActionList ?? [];
      const navigationActions: NavigationTarget[] = [];
      const blockingActions: any[] = [];
      for (const action of clientActions) {
        if (!action) continue;
        if (action.type === "navigate") {
          const target = action as any;
          navigationActions.push({
            path: typeof target.path === "string" ? target.path : "",
            query: target.query && typeof target.query === "object" ? target.query : undefined,
            replace: target.replace === true,
            back: target.back === true,
          });
          continue;
        }
        blockingActions.push(action);
      }
      if (blockingActions.length) {
        return {
          requestId: safeRequestId,
          isSuccess: false,
          structuredError: {
            code: "MCP_AUTH_UI_REQUIRED",
            message: "Manage authorization in Plugins.",
            manage_path: "/plugins",
            contractVersion: this.contractVersion,
          },
          fallbackActionList: [],
        };
      }

      this.viewStateStore.recordRemoteDataSnapshot(safeRequestId, response.returnData ?? {});
      return {
        requestId: safeRequestId,
        isSuccess: true,
        navigationActions,
        stateUpdate: response.statePatch ?? response.returnData ?? {},
        stateRemovedKeys: response.stateRemovedKeys,
        dataVersion: response.dataVersion,
        streamed: response.streamed,
        fallbackActionList: response.fallbackActionList ?? [],
        route: response.route,
        stateVersion: response.stateVersion,
      };
    } catch (error: any) {
      return {
        requestId: safeRequestId,
        isSuccess: false,
        structuredError: {
          code: "BRIDGE_TIMEOUT_OR_FAIL",
          message: error.message,
          contractVersion: this.contractVersion,
        },
        fallbackActionList: [{ type: "PARTIAL_DEGRADATION" }],
      };
    }
  }

  private createRequestId(): string {
    return `req-${Math.random().toString(16).slice(2, 10)}`;
  }
}
